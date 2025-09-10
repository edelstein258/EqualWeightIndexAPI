"""
Export service for generating Excel exports of index data.
Creates multi-sheet, well-formatted .xlsx files for performance, compositions, and changes.
"""
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pandas as pd
import structlog

from app.core.config import get_settings
from app.core.database import DatabaseManager, get_db

logger = structlog.get_logger(__name__)


class ExportService:
    """Service for exporting index data to Excel files."""

    def __init__(self, db: DatabaseManager = None):
        self.settings = get_settings()
        self.db = db or get_db()
        self.export_dir = Path(self.settings.export_directory)
        self.export_dir.mkdir(parents=True, exist_ok=True)

    def export_data(
        self,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        include_performance: bool = True,
        include_compositions: bool = True,
        include_changes: bool = True,
    ) -> Dict:
        """
        Export selected datasets to an Excel workbook with multiple sheets.
        Returns details including file path, size, and record counts.
        """
        # Resolve date range
        if start_date and end_date and end_date < start_date:
            raise ValueError("end_date must be after start_date")

        # File name
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        date_part = (
            f"_{start_date.isoformat()}_{end_date.isoformat()}"
            if start_date and end_date
            else ""
        )
        file_name = f"equal_weight_index_export{date_part}_{ts}.xlsx"
        export_path = self.export_dir / file_name

        # Gather dataframes
        sheets: List[Tuple[str, pd.DataFrame]] = []
        counts: Dict[str, int] = {}

        if include_performance:
            perf_df = self._fetch_performance_df(start_date, end_date)
            sheets.append(("Performance", perf_df))
            counts["performance"] = len(perf_df)

            # Analytics sheet
            analytics_df = self._compute_performance_analytics_df(perf_df)
            sheets.append(("Performance_Analytics", analytics_df))

        if include_compositions:
            comp_df = self._fetch_compositions_df(start_date, end_date)
            sheets.append(("Compositions", comp_df))
            counts["compositions"] = len(comp_df)

            # Sector allocation summary
            if not comp_df.empty and "sector" in comp_df.columns:
                sector_df = (
                    comp_df.groupby(["date", "sector"])  # type: ignore
                    .agg(total_weight=("weight", "sum"), stock_count=("symbol", "count"))
                    .reset_index()
                )
                sheets.append(("Sector_Allocation", sector_df))

        if include_changes:
            changes_df = self._fetch_changes_df(start_date, end_date)
            sheets.append(("Composition_Changes", changes_df))
            counts["changes"] = len(changes_df)

            # Changes summary by date
            if not changes_df.empty:
                summary_df = (
                    changes_df.groupby(["date", "action"]).size().unstack(fill_value=0).reset_index()
                )
                sheets.append(("Changes_Summary", summary_df))

        # Create workbook
        self._write_excel(export_path, sheets)
        file_size = export_path.stat().st_size if export_path.exists() else 0

        logger.info("Export created", path=str(export_path), size=file_size, counts=counts)
        return {
            "export_file": str(export_path),
            "file_size": file_size,
            "records_exported": counts,
        }

    def _date_filter_clause(self, col: str, start_date: Optional[date], end_date: Optional[date]) -> Tuple[str, list]:
        where = []
        params: list = []
        if start_date:
            where.append(f"{col} >= ?")
            params.append(start_date.isoformat())
        if end_date:
            where.append(f"{col} <= ?")
            params.append(end_date.isoformat())
        clause = (" WHERE " + " AND ".join(where)) if where else ""
        return clause, params

    def _fetch_performance_df(self, start_date: Optional[date], end_date: Optional[date]) -> pd.DataFrame:
        clause, params = self._date_filter_clause("date", start_date, end_date)
        query = f"""
            SELECT 
                date,
                index_value,
                daily_return,
                cumulative_return,
                total_market_cap,
                total_notional_value,
                number_of_stocks,
                volatility
            FROM index_performance
            {clause}
            ORDER BY date
        """
        return self.db.execute_query_df(query, params)

    def _compute_performance_analytics_df(self, perf_df: pd.DataFrame) -> pd.DataFrame:
        if perf_df.empty:
            return pd.DataFrame()
        df = perf_df.copy()
        # Basic stats
        total_days = len(df)
        final_value = df["index_value"].iloc[-1]
        initial_value = df["index_value"].iloc[0]
        total_return = (final_value / initial_value - 1) * 100 if initial_value else None
        avg_daily = df["daily_return"].dropna().mean() if "daily_return" in df else None
        vol = df["daily_return"].dropna().std() if "daily_return" in df else None
        best = df["daily_return"].dropna().max() if "daily_return" in df else None
        worst = df["daily_return"].dropna().min() if "daily_return" in df else None
        return pd.DataFrame([
            {
                "total_days": total_days,
                "initial_index_value": initial_value,
                "final_index_value": final_value,
                "total_return_pct": total_return,
                "avg_daily_return": avg_daily,
                "daily_volatility": vol,
                "best_day": best,
                "worst_day": worst,
            }
        ])

    def _fetch_compositions_df(self, start_date: Optional[date], end_date: Optional[date]) -> pd.DataFrame:
        clause, params = self._date_filter_clause("ic.date", start_date, end_date)
        query = f"""
            SELECT 
                ic.date,
                ic.symbol,
                s.company_name,
                s.sector,
                s.industry,
                ic.rank_by_market_cap,
                ic.market_cap,
                ic.weight,
                ic.price,
                ic.shares_in_index,
                ic.notional_value
            FROM index_compositions ic
            JOIN stocks s ON ic.symbol = s.symbol
            {clause}
            ORDER BY ic.date, ic.rank_by_market_cap
        """
        return self.db.execute_query_df(query, params)

    def _fetch_changes_df(self, start_date: Optional[date], end_date: Optional[date]) -> pd.DataFrame:
        clause, params = self._date_filter_clause("cc.date", start_date, end_date)
        query = f"""
            SELECT 
                cc.date,
                cc.symbol,
                s.company_name,
                cc.action,
                cc.previous_rank,
                cc.new_rank,
                cc.market_cap,
                cc.replaced_symbol,
                cc.reason
            FROM composition_changes cc
            LEFT JOIN stocks s ON cc.symbol = s.symbol
            {clause}
            ORDER BY cc.date DESC, cc.action, cc.symbol
        """
        return self.db.execute_query_df(query, params)

    def _write_excel(self, path: Path, sheets: List[Tuple[str, pd.DataFrame]]) -> None:
        with pd.ExcelWriter(path, engine="xlsxwriter") as writer:
            workbook = writer.book
            # Formats
            fmt_header = workbook.add_format({"bold": True, "bg_color": "#F2F2F2"})
            fmt_percent = workbook.add_format({"num_format": "0.00%"})
            fmt_number = workbook.add_format({"num_format": "#,##0.00"})
            fmt_integer = workbook.add_format({"num_format": "#,##0"})
            fmt_date = workbook.add_format({"num_format": "yyyy-mm-dd"})

            for sheet_name, df in sheets:
                # Truncate very long sheet names
                safe_name = sheet_name[:31]
                if df is None:
                    df = pd.DataFrame()
                df.to_excel(writer, sheet_name=safe_name, index=False)
                ws = writer.sheets[safe_name]

                # Apply header format
                if not df.empty:
                    ws.set_row(0, None, fmt_header)

                    # Auto width
                    for idx, col in enumerate(df.columns):
                        max_len = max(df[col].astype(str).map(len).max(), len(col))
                        ws.set_column(idx, idx, min(max_len + 2, 40))

                    # Apply basic numeric formats
                    for idx, col in enumerate(df.columns):
                        col_l = col.lower()
                        if "date" in col_l:
                            ws.set_column(idx, idx, None, fmt_date)
                        elif any(key in col_l for key in ["return", "weight"]):
                            ws.set_column(idx, idx, None, fmt_percent)
                        elif any(key in col_l for key in ["value", "price", "market_cap", "notional", "volatility"]):
                            ws.set_column(idx, idx, None, fmt_number)
                        elif any(key in col_l for key in ["volume", "shares", "rank", "count"]):
                            ws.set_column(idx, idx, None, fmt_integer)

