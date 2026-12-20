"""Reproducible sample data with deliberate quality issues."""

import csv
import io
from datetime import date, timedelta


def sample_data():
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["customer_id", "age", "region", "revenue", "purchase_date", "category",
                     "quantity", "payment_method", "returned"])
    regions = ["Java", "Sumatra", "Kalimantan", "Sulawesi", "Bali"]
    for i in range(180):
        row = [str(i + 1).zfill(5), "" if i % 17 == 0 else 20 + i * 7 % 57,
               regions[i % 5], "" if i % 29 == 0 else 96000000 if i == 176 else 4500000 + (4 - i % 5) * 580000 + i * 9973 % 3000000,
               date(2026, 1, 1) + timedelta(days=i % 94), ["Retail", "Wholesale", "Online"][i % 3],
               1 + i * 5 % 11, ["Transfer", "Card", "Cash"][i % 3], str(i % 13 == 0).lower()]
        writer.writerow(row)
        if i % 49 == 0:
            writer.writerow(row)
    return buffer.getvalue().encode()


DEFINITIONS = {
    "age": {"label": "Age", "meaning": "Age of the customer in years.", "unit": "years",
            "aggregations": ["mean", "min", "max", "count"], "confirmed": True},
    "region": {"label": "Regions", "meaning": "Indonesian region associated with the sale.", "unit": "",
               "aggregations": [], "confirmed": True},
    "revenue": {"label": "Revenue", "meaning": "Total transaction value in Indonesian Rupiah.", "unit": "IDR",
                "aggregations": ["sum", "mean", "min", "max", "count"], "confirmed": True},
}
