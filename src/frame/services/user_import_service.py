"""导入和执行前复查同一份账号范围，保留原 Excel 写回路径。"""
import csv
import hashlib
import json
from pathlib import Path

from src.frame.common.exceptions import BusinessException


class UserDataChanged(BusinessException):
    pass


def recognized_header(worksheet):
    account_names = ("账号","用户名","帐号","学号","手机号","username","account")
    password_names = ("密码","password","口令")
    for index,row in enumerate(worksheet.iter_rows(min_row=1,max_row=10,values_only=True),1):
        names = [str(value or "").strip().lower() for value in row]
        a = next((i+1 for i,v in enumerate(names) if v in account_names),None)
        p = next((i+1 for i,v in enumerate(names) if v in password_names),None)
        if a is not None and p is not None:
            return a,p,index+1
    return None


def inspect_file(path):
    from openpyxl import load_workbook

    try:
        book = load_workbook(path, read_only=True, data_only=True)
        try:
            # 将有账号、密码标题的工作表排到前面，仍保留全部工作表供选择。
            return sorted(book.sheetnames,key=lambda name: recognized_header(book[name]) is None)
        finally:
            book.close()
    except Exception as exc:
        raise BusinessException(f"无法读取 Excel：{exc}") from exc


def detect_columns(path, sheet, *, report_header=False):
    from openpyxl import load_workbook
    from openpyxl.utils.cell import get_column_letter

    book = load_workbook(path, read_only=True, data_only=True)
    try:
        ws = book[sheet]
        header = recognized_header(ws)
        account,password,start = header or (1,2,1)
        last = start
        for i, row in enumerate(ws.iter_rows(min_row=start, max_col=max(account,password), values_only=True), start):
            if any(value is not None and str(value).strip() for value in (row[account-1],row[password-1])):
                last = i
        a, p = get_column_letter(account), get_column_letter(password)
        info = dict(workbook_addr=str(Path(path).resolve()),sheet_name=sheet,
                    username_start_cell=f"{a}{start}",username_end_cell=f"{a}{last}",
                    password_start_cell=f"{p}{start}",password_end_cell=f"{p}{last}")
        if report_header:
            info["used_default_columns"] = header is None
        return info
    finally:
        book.close()


def _check(rows):
    valid, errors, seen = [], [], set()
    for index, account, password in rows:
        account = "" if account is None else str(account).strip()
        password = "" if password is None else str(password)
        if not account or not password.strip():
            errors.append(f"第 {index} 行账号或密码为空，请补全。")
        elif account in seen:
            errors.append(f"第 {index} 行账号重复，请只保留一行。")
        else:
            seen.add(account)
            valid.append({"username": account, "password": password})
    if not valid:
        errors.append("没有有效账号")
    return valid, errors


def parse_text(text):
    rows = []
    for index, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        pieces = next(csv.reader([line], delimiter="\t" if "\t" in line else ","))
        rows.append((index, pieces[0] if pieces else "", pieces[1] if len(pieces) == 2 else ""))
    return _check(rows)


def review_excel(info):
    from openpyxl import load_workbook
    from openpyxl.utils.cell import coordinate_from_string, column_index_from_string

    # 与执行器读取的实际值一致，并拒绝可能被 Excel 重算的凭据公式。
    book = load_workbook(info["workbook_addr"], read_only=True, data_only=False)
    try:
        ws = book[info["sheet_name"]]
        ac, start = coordinate_from_string(info["username_start_cell"])
        ac2, end = coordinate_from_string(info["username_end_cell"])
        pc, ps = coordinate_from_string(info["password_start_cell"])
        pc2, pe = coordinate_from_string(info["password_end_cell"])
        if ac != ac2 or pc != pc2 or start != ps or end != pe or start > end or ac == pc:
            raise BusinessException("账号和密码必须位于不同列且行范围相同")
        ai, pi = column_index_from_string(ac), column_index_from_string(pc)
        rows = []
        formula_errors = []
        for i,row in enumerate(ws.iter_rows(min_row=start,max_row=end,max_col=max(ai,pi)),start):
            account,password = row[ai-1],row[pi-1]
            if account.data_type=="f" or password.data_type=="f":
                formula_errors.append(f"第 {i} 行账号或密码是公式，请转换为文本值")
                continue
            rows.append((i,account.value,password.value))
        users, errors = _check(rows)
        return users, errors + formula_errors
    finally:
        book.close()


def account_digest(accounts):
    return hashlib.sha256(json.dumps(list(accounts), ensure_ascii=False).encode()).hexdigest()


def signature(info):
    # 只保存账号及位置校验摘要，密码仍由原文件提供。
    users, errors = review_excel(info)
    if errors:
        raise BusinessException("\n".join(errors[:20]))
    return account_digest(u["username"] for u in users)


def check_before_start(info, expected):
    if expected:
        try:
            current = signature(info)
        except Exception as exc:
            raise UserDataChanged(f"Excel 用户范围校验失败：{exc}") from exc
        if current != expected:
            raise UserDataChanged("Excel 账号或顺序发生变化，请重新确认并创建批次")
