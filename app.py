import io
import re
from datetime import datetime
from typing import Dict, List, Tuple, Optional

import pandas as pd
import streamlit as st

HEADER_TRANSLATIONS: Dict[str, str] = {
    "項次": "No.",
    "案號": "Case No.",
    "申請案號": "Application No.",
    "註冊/審定號": "Registration/Approval No.",
    "正註冊/審定號": "Original Registration/Approval No.",
    "原分割申請號": "Original Divisional Application No.",
    "商標圖樣": "Trademark Image",
    "商標名稱": "Trademark Name",
    "商品類別": "Class",
    "商標種類": "Mark Type",
    "優先權日/首次申請國(地區)": "Priority Date/First Filing Country (Region)",
    "申請日": "Application Date",
    "展覽會優先權日/展覽會名稱": "Exhibition Priority Date/Exhibition Name",
    "國籍": "Nationality",
    "申請人": "Applicant",
    "申請人英文名稱": "Applicant's English Name",
    "申請人地址": "Applicant's Address",
    "代理人": "Agent",
    "註冊公告日(卷期)": "Registration Publication Date (Issue)",
    "審定公告日(卷期)": "Approval Publication Date (Issue)",
    "撤銷公告日(卷期)": "Revocation Publication Date (Issue)",
    "專用期限": "Exclusive Period Expiration Date",
    "專用期間": "Exclusive Period",
    "無效/撤銷原因(分割註記)": "Invalidation/Revocation Reason (Divisional Note)",
    "案由": "Case Type",
}

COMMON_VALUE_TRANSLATIONS: Dict[str, str] = {
    "中華民國": "Taiwan",
    "商標": "Trademark",
    "證明標章": "Certification Mark",
    "團體商標": "Collective Trademark",
    "團體標章": "Collective Mark",
    "申請案": "Application",
    "註冊案": "Registration",
    "核駁案": "Refusal",
    "異議案": "Opposition",
    "評定案": "Invalidation",
    "廢止案": "Revocation",
}

# Matches ROC dates such as 114/10/02, 090/06/01, 114.10.02, 114-10-02, 114年10月2日.
ROC_DATE_RE = re.compile(r"(?<!\d)(\d{2,3})\s*(?:/|\.|-|年)\s*(\d{1,2})\s*(?:/|\.|-|月)\s*(\d{1,2})\s*(?:日)?")


def roc_to_datetime(roc_year: str, month: str, day: str) -> Optional[datetime]:
    try:
        year = int(roc_year) + 1911
        month_i = int(month)
        day_i = int(day)
        return datetime(year, month_i, day_i)
    except Exception:
        return None


def format_date(dt: datetime, date_style: str) -> str:
    if date_style == "Month D, YYYY":
        return f"{dt.strftime('%B')} {dt.day}, {dt.year}"
    return f"{dt.year:04d}/{dt.month:02d}/{dt.day:02d}"


def convert_roc_dates_in_text(value, date_style: str):
    if pd.isna(value):
        return ""

    # Preserve non-string numeric values as-is where possible.
    if not isinstance(value, str):
        return value

    def repl(match: re.Match) -> str:
        dt = roc_to_datetime(match.group(1), match.group(2), match.group(3))
        if dt is None:
            return match.group(0)
        return format_date(dt, date_style)

    return ROC_DATE_RE.sub(repl, value)


def extract_registration_date(exclusive_period_value, date_style: str) -> str:
    if pd.isna(exclusive_period_value):
        return ""

    text = str(exclusive_period_value).strip()
    if not text:
        return ""

    # Prefer the date before ~ / ～, as requested.
    start_part = re.split(r"[~～]", text, maxsplit=1)[0].strip()
    match = ROC_DATE_RE.search(start_part)
    if not match:
        match = ROC_DATE_RE.search(text)
    if not match:
        return ""

    dt = roc_to_datetime(match.group(1), match.group(2), match.group(3))
    if dt is None:
        return ""
    return format_date(dt, date_style)


def find_header_row(raw: pd.DataFrame) -> int:
    """Find the likely header row by scoring known TIPO column names."""
    max_scan = min(len(raw), 30)
    best_idx = 0
    best_score = -1
    known = set(HEADER_TRANSLATIONS.keys())

    for idx in range(max_scan):
        row_values = [str(x).strip() for x in raw.iloc[idx].tolist() if not pd.isna(x)]
        score = sum(1 for x in row_values if x in known)
        # Extra weight for core fields.
        if "專用期間" in row_values:
            score += 3
        if "申請案號" in row_values:
            score += 2
        if "商標名稱" in row_values:
            score += 2
        if score > best_score:
            best_score = score
            best_idx = idx
    return best_idx


def make_unique_headers(headers: List[str]) -> List[str]:
    seen = {}
    result = []
    for i, header in enumerate(headers):
        h = str(header).strip() if not pd.isna(header) and str(header).strip() else f"Column {i + 1}"
        count = seen.get(h, 0)
        if count:
            result.append(f"{h}.{count + 1}")
        else:
            result.append(h)
        seen[h] = count + 1
    return result


def process_dataframe(raw: pd.DataFrame, date_style: str, translate_common_values: bool) -> pd.DataFrame:
    header_row = find_header_row(raw)
    headers = make_unique_headers(raw.iloc[header_row].tolist())
    data = raw.iloc[header_row + 1:].copy()
    data.columns = headers
    data = data.dropna(how="all")

    # Create Registration Date from the original 專用期間 column before translating headers.
    if "專用期間" in data.columns:
        insert_at = list(data.columns).index("專用期間") + 1
        registration_dates = data["專用期間"].apply(lambda x: extract_registration_date(x, date_style))
        data.insert(insert_at, "Registration Date", registration_dates)
    else:
        data["Registration Date"] = ""

    # Convert ROC dates anywhere in text cells.
    data = data.map(lambda x: convert_roc_dates_in_text(x, date_style))

    # Optional fixed-value translation for common TIPO values.
    if translate_common_values:
        data = data.map(lambda x: COMMON_VALUE_TRANSLATIONS.get(x, x) if isinstance(x, str) else x)

    # Translate headers.
    translated_columns = []
    for col in data.columns:
        translated_columns.append(HEADER_TRANSLATIONS.get(col, col))
    data.columns = make_unique_headers(translated_columns)

    return data


def read_uploaded_workbook(uploaded_file) -> Dict[str, pd.DataFrame]:
    name = uploaded_file.name.lower()
    content = uploaded_file.read()
    bio = io.BytesIO(content)

    if name.endswith(".ods"):
        excel_file = pd.ExcelFile(bio, engine="odf")
    elif name.endswith(".xlsx"):
        excel_file = pd.ExcelFile(bio, engine="openpyxl")
    elif name.endswith(".xls"):
        excel_file = pd.ExcelFile(bio)
    else:
        raise ValueError("目前支援 .ods、.xlsx、.xls 檔案。")

    sheets = {}
    for sheet_name in excel_file.sheet_names:
        sheets[sheet_name] = excel_file.parse(sheet_name, dtype=str, header=None)
    return sheets


def export_to_xlsx(processed_sheets: Dict[str, pd.DataFrame]) -> bytes:
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="xlsxwriter") as writer:
        for sheet_name, df in processed_sheets.items():
            safe_sheet_name = str(sheet_name)[:31] if sheet_name else "Sheet1"
            df.to_excel(writer, index=False, sheet_name=safe_sheet_name)
            worksheet = writer.sheets[safe_sheet_name]
            workbook = writer.book
            header_format = workbook.add_format({
                "bold": True,
                "text_wrap": True,
                "valign": "top",
                "bg_color": "#D9EAF7",
                "border": 1,
            })
            body_format = workbook.add_format({"text_wrap": True, "valign": "top"})
            for col_idx, col_name in enumerate(df.columns):
                worksheet.write(0, col_idx, col_name, header_format)
                sample_values = [str(col_name)] + [str(x) for x in df.iloc[:200, col_idx].fillna("").tolist()]
                width = min(max(max(len(v) for v in sample_values) + 2, 10), 38)
                worksheet.set_column(col_idx, col_idx, width, body_format)
            worksheet.freeze_panes(1, 0)
            if len(df) > 0 and len(df.columns) > 0:
                worksheet.autofilter(0, 0, len(df), len(df.columns) - 1)
    return output.getvalue()


st.set_page_config(page_title="TIPO 報表英文轉換器", layout="wide")
st.title("TIPO 報表英文轉換器")
st.caption("上傳 TIPO 下載的 .ods / .xlsx / .xls 報表後，自動翻譯欄位、轉換民國日期，並依「專用期間」新增 Registration Date 欄位。")

uploaded_file = st.file_uploader("上傳 TIPO 報表", type=["ods", "xlsx", "xls"])

date_style_label = st.radio(
    "日期輸出格式",
    ["May 21, 2024", "2024/05/21"],
    horizontal=True,
)
date_style = "Month D, YYYY" if date_style_label == "May 21, 2024" else "YYYY/MM/DD"

translate_common_values = st.checkbox("同時翻譯常見固定值（例如：中華民國、商標、申請案）", value=False)

if uploaded_file is not None:
    try:
        raw_sheets = read_uploaded_workbook(uploaded_file)
        processed = {
            sheet_name: process_dataframe(df, date_style, translate_common_values)
            for sheet_name, df in raw_sheets.items()
        }

        st.success("轉換完成。")

        first_sheet_name = next(iter(processed.keys()))
        st.subheader(f"預覽：{first_sheet_name}")
        st.dataframe(processed[first_sheet_name].head(50), use_container_width=True)

        output_bytes = export_to_xlsx(processed)
        base_name = uploaded_file.name.rsplit('.', 1)[0]
        st.download_button(
            "下載英文版 Excel",
            data=output_bytes,
            file_name=f"{base_name}_EN.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    except Exception as exc:
        st.error(f"轉換失敗：{exc}")
        st.info("請確認檔案是否為 TIPO 匯出的表格式報表，且至少含有欄位列。")
