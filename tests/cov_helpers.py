"""Builders for tiny crafted input workbooks (2 SKUs, 1 plant, 2 months) that pass validate_input cleanly; tests break one thing at a time."""
import datetime
import itertools

import openpyxl

_n = itertools.count()


def base() -> dict:
    """sheet -> {"h": headers (row 3), "r": data rows (from row 4)}"""
    return {
        "Read_Me": {"h": ["Note"], "r": [["hello"]]},
        "Run_Control": {"h": ["Parameter", "Value"], "r": [["Input_Origin", "PSI Nov26"]]},
        "SKU_Master": {"h": ["SAP_Code", "Country", "PPP_Legacy_Superseded", "BML"], "r": [[1001, "MOZ", None, "YES"], [1002, "MOZ", None, "NO"]]},
        "Demand_Forecast": {"h": ["SAP_Code", "Country", "Dec 2026", "Jan 2027"], "r": [[1001, "MOZ", 10, 20], [1002, "MOZ", 5, 5]]},
        "Opening_Inventory_FG": {"h": ["SAP_Code", "Country", "Opening_Qty_Dec"], "r": [[1001, "MOZ", 3], [1002, "MOZ", 4]]},
        "BOM": {"h": ["FG_Material", "FG_Name", "Component", "Qty_Per_FG_Unit"], "r": [[1001, "a", 7001, 1], [1002, "b", 7001, 2]]},
        "Material_Master": {"h": ["Component", "Conversion_Factor", "Lead_Time_Days", "Opening_Stock_Dec", "Receipts_Dec", "Receipts_Jan", "Source_Data_Flag"], "r": [[7001, 1, 30, 100, 0, 0, "OK"]]},
        "MP_Capacity": {"h": ["Plant", "Working_Days_Dec", "Working_Days_Jan"], "r": [["BML", 20, 22]]},
        "Plant_Capacity": {"h": ["Plant"], "r": [["BML"]]},
        "Plant_PPP": {"h": ["Plant", "Category", "Product_Name", "PPP_Dec", "PPP_Jan"], "r": [["BML", "cat", "prod", 5, 5]]},
        "Plant_Manpower": {"h": ["Plant", "Total_Manpower"], "r": [["BML", 100]]},
        "Production_Minimums": {"h": ["Plant"], "r": []},
        "Material_Policy": {"h": ["Parameter", "Value"], "r": [["Plan_Start_Date", datetime.datetime(2026, 12, 1)]]},
        "Plan_Policy": {"h": ["Parameter", "Value"], "r": [["Safety_Stock_Days", 30], ["Cover_Band_1_Days", 2], ["Cover_Band_2_Days", 4]]},
        "Input_Checks": {"h": ["Check"], "r": []},
        "Line_Types": {"h": ["Type"], "r": []},
        "Line_Capacity": {"h": ["Line"], "r": []},
        "Overtime": {"h": ["Plant", "OT_Max_Dec", "OT_Max_Jan"], "r": [["BML", 2, 2]]},
    }


def col(S, sheet, header):
    return S[sheet]["h"].index(header)


def setv(S, sheet, header, value, row=0):
    S[sheet]["r"][row][col(S, sheet, header)] = value


def write(tmp_path, S) -> str:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, d in S.items():
        ws = wb.create_sheet(name)
        for c, h in enumerate(d["h"], 1):
            ws.cell(3, c, h)
        for r, row in enumerate(d["r"], 4):
            for c, v in enumerate(row, 1):
                ws.cell(r, c, v)
    p = tmp_path / f"in_{next(_n)}.xlsx"
    wb.save(p)
    return str(p)
