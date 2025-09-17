"""
Simplified export service for generating Excel exports.
Simple SQL queries to export all data with clean formatting.
"""
from datetime import datetime
from pathlib import Path
from typing import Dict

import pandas as pd
import logging

from app.core.config import get_settings
from app.core.database import DatabaseManager, get_db
from app.services.data_service import DataRetrievalService

logger = logging.getLogger(__name__)


class ExportService:
    """Simplified service for exporting all index data to Excel."""

    def __init__(self, db: DatabaseManager = None, data_service: DataRetrievalService = None):
        self.settings = get_settings()
        self.db = db or get_db()
        self.data_service = data_service or DataRetrievalService(db=self.db)
        self.export_dir = Path(self.settings.export_directory)
        self.export_dir.mkdir(parents=True, exist_ok=True)

    def export_all_data(self) -> Dict:
        """
        Export all index data to Excel - no filters, just simple SQL queries.
        Three sheets: Performance, Compositions, Changes.
        """
        # Simple file name with timestamp
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        file_name = f"equal_weight_index_export_{ts}.xlsx"
        export_path = self.export_dir / file_name

        # Get all data with simple SQL queries
        performance_df = self._get_all_performance()
        compositions_df = self._get_all_compositions() 
        changes_df = self._get_all_changes()

        # Count records
        counts = {
            "performance": len(performance_df),
            "compositions": len(compositions_df),
            "changes": len(changes_df)
        }
        # log the df heads for debugging
        logger.info(f"Performance data sample:\n{performance_df.head()}")
        logger.info(f"Compositions data sample:\n{compositions_df.head()}")
        logger.info(f"Changes data sample:\n{changes_df.head()}")

        # Write to Excel with clean formatting
        self._write_excel(export_path, performance_df, compositions_df, changes_df)
        
        file_size = export_path.stat().st_size if export_path.exists() else 0

        logger.info(f"Export created path={export_path} size={file_size} counts={counts}")
        return {
            "export_file": str(export_path),
            "file_size": file_size,
            "records_exported": counts
        }

    def _get_all_performance(self) -> pd.DataFrame:
        """Get all performance data using shared query method."""
        data = self.data_service.get_performance_data()
        return pd.DataFrame(data)

    def _get_all_compositions(self) -> pd.DataFrame:
        """Get all composition data using shared query method."""
        data = self.data_service.get_composition_data()
        return pd.DataFrame(data)

    def _get_all_changes(self) -> pd.DataFrame:
        """Get all composition changes using shared query method."""
        data = self.data_service.get_changes_data()
        return pd.DataFrame(data)

    def _write_excel(self, path: Path, performance_df: pd.DataFrame, compositions_df: pd.DataFrame, changes_df: pd.DataFrame) -> None:
        """Write data to Excel with clean headers and numeric formatting."""
        with pd.ExcelWriter(path, engine="xlsxwriter") as writer:
            workbook = writer.book
            
            # Define clean formats
            fmt_header = workbook.add_format({"bold": True, "bg_color": "#F2F2F2"})
            fmt_percent = workbook.add_format({"num_format": "0.00%"})
            fmt_number = workbook.add_format({"num_format": "#,##0.00"})
            fmt_integer = workbook.add_format({"num_format": "#,##0"})
            fmt_date = workbook.add_format({"num_format": "yyyy-mm-dd"})

            # Write sheets
            sheets = [
                ("Performance", performance_df),
                ("Compositions", compositions_df), 
                ("Changes", changes_df)
            ]

            for sheet_name, df in sheets:
                if df.empty:
                    continue
                    
                df.to_excel(writer, sheet_name=sheet_name, index=False)
                ws = writer.sheets[sheet_name]

                # Apply clean header format
                ws.set_row(0, None, fmt_header)

                # Auto-size columns
                for idx, col in enumerate(df.columns):
                    max_len = max(df[col].astype(str).map(len).max(), len(col))
                    ws.set_column(idx, idx, min(max_len + 2, 40))

                # Apply numeric formatting
                for idx, col in enumerate(df.columns):
                    col_l = col.lower()
                    if "date" in col_l:
                        ws.set_column(idx, idx, None, fmt_date)
                    elif any(key in col_l for key in ["return", "weight"]):
                        ws.set_column(idx, idx, None, fmt_percent)
                    elif any(key in col_l for key in ["price", "market_cap", "notional_value"]):
                        ws.set_column(idx, idx, None, fmt_number)
                    elif any(key in col_l for key in ["rank", "shares"]):
                        ws.set_column(idx, idx, None, fmt_integer)

