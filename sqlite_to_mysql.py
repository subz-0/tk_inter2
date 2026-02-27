import ast
import getpass
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
import traceback
from datetime import datetime

import matplotlib
matplotlib.use("QtAgg")
import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.backends.backend_qtagg import NavigationToolbar2QT as NavigationToolbar

from PySide6.QtCore import Qt, QDate, QThread, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QListWidget,
    QListWidgetItem,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

try:
    import mplcursors
    MPLCURSORS_AVAILABLE = True
except Exception:
    MPLCURSORS_AVAILABLE = False


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "Data")
DEFAULT_DB = os.path.join(DATA_DIR, "database.db")
SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")
EXPORT_DIR = os.path.join(DATA_DIR, "exportacoes")
JSON_DIR = os.path.join(DATA_DIR, "json")
BACKUP_DIR = os.path.join(DATA_DIR, "Backups")
LOGS_DIR = os.path.join(DATA_DIR, "logs")

for d in [DATA_DIR, EXPORT_DIR, BACKUP_DIR, LOGS_DIR, JSON_DIR]:
    os.makedirs(d, exist_ok=True)

try:
    CURRENT_USER = getpass.getuser()
except Exception:
    CURRENT_USER = "unknown"


class Config:
    def __init__(self):
        self.visual_cols = {}
        self.report_cols = []
        self.col_types = {}
        self.col_standardization = {}
        self.db_path = ""
        self.load()

    def get_visual(self, table, allcols):
        v = self.visual_cols.get(table)
        if v is None:
            v = self.visual_cols.get("*")
        return v if v is not None else allcols

    def set_visual(self, table, cols):
        self.visual_cols[table] = cols
        self.save()

    def get_report(self, allcols):
        return self.report_cols if self.report_cols else allcols

    def set_report(self, cols):
        self.report_cols = cols
        self.save()

    def get_col_type(self, table, col):
        if table in self.col_types and col in self.col_types[table]:
            return self.col_types[table][col]
        if "*" in self.col_types and col in self.col_types["*"]:
            return self.col_types["*"][col]
        return "text"

    def set_col_type(self, table, col, type_str):
        self.col_types.setdefault(table, {})[col] = type_str
        self.save()

    def get_col_standardization(self, table, col):
        if table in self.col_standardization and col in self.col_standardization[table]:
            std = self.col_standardization[table][col]
            return {"mode": std.get("mode", "free"), "values": std.get("values", []), "required": std.get("required", False)}
        if "*" in self.col_standardization and col in self.col_standardization["*"]:
            std = self.col_standardization["*"][col]
            return {"mode": std.get("mode", "free"), "values": std.get("values", []), "required": std.get("required", False)}
        return {"mode": "free", "values": [], "required": False}

    def set_col_standardization(self, table, col, mode, values, required=False):
        self.col_standardization.setdefault(table, {})[col] = {
            "mode": mode,
            "values": list(values),
            "required": bool(required),
        }
        self.save()

    def set_db_path(self, path):
        self.db_path = path
        self.save()

    def save(self):
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "visual_cols": self.visual_cols,
                    "report_cols": self.report_cols,
                    "col_types": self.col_types,
                    "col_standardization": self.col_standardization,
                    "db_path": self.db_path,
                },
                f,
                ensure_ascii=False,
                indent=2,
            )

    def load(self):
        if os.path.isfile(SETTINGS_FILE):
            try:
                with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                self.visual_cols = data.get("visual_cols", {})
                self.report_cols = data.get("report_cols", [])
                self.col_types = data.get("col_types", {})
                self.col_standardization = data.get("col_standardization", {})
                self.db_path = data.get("db_path", "")
            except Exception:
                pass


config = Config()
DB_FILE = config.db_path if config.db_path else DEFAULT_DB


def get_conn():
    return sqlite3.connect(DB_FILE)


def ensure_dirs_for_backup_and_logs():
    os.makedirs(BACKUP_DIR, exist_ok=True)
    os.makedirs(LOGS_DIR, exist_ok=True)


def copy_db_backup():
    try:
        ensure_dirs_for_backup_and_logs()
        date_folder = datetime.now().strftime("%Y-%m-%d")
        folder = os.path.join(BACKUP_DIR, date_folder)
        os.makedirs(folder, exist_ok=True)
        tsfile = datetime.now().strftime("%H%M%S_%f")
        filename = f"backup dp {tsfile}.db"
        dst = os.path.join(folder, filename)
        if os.path.isfile(DB_FILE):
            shutil.copy2(DB_FILE, dst)
            return dst
    except Exception:
        pass
    return None


def write_log_file(payload):
    try:
        ensure_dirs_for_backup_and_logs()
        date_folder = datetime.now().strftime("%Y-%m-%d")
        folder = os.path.join(LOGS_DIR, date_folder)
        os.makedirs(folder, exist_ok=True)
        tsfile = datetime.now().strftime("%H%M%S_%f")
        path = os.path.join(folder, f"{tsfile}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        return path
    except Exception:
        return None


def listar_tabelas():
    try:
        con = get_conn()
    except Exception:
        return []
    cur = con.cursor()
    cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")
    tbl = [r[0] for r in cur.fetchall()]
    con.close()
    return tbl


def get_table_columns(tablename):
    try:
        con = get_conn()
    except Exception:
        return []
    cur = con.cursor()
    cur.execute(f'PRAGMA table_info("{tablename}")')
    cols = [r[1] for r in cur.fetchall()]
    con.close()
    return cols


def fetch_table(tablename):
    try:
        con = get_conn()
        df = pd.read_sql(f'SELECT * FROM "{tablename}"', con)
        con.close()
        return df
    except Exception:
        return pd.DataFrame()


def table_has_id(tablename, idval):
    try:
        con = get_conn()
        cur = con.cursor()
        cur.execute(f'SELECT COUNT(1) FROM "{tablename}" WHERE id=?', (idval,))
        res = cur.fetchone()[0]
        con.close()
        return res > 0
    except Exception:
        return False



def _months_for_tipo_parcela(tipo_parcela):
    mapa_texto = {
        "mensal": 1,
        "bimestral": 2,
        "trimestral": 3,
        "semestral": 6,
        "anual": 12,
    }
    if tipo_parcela is None:
        return 1
    t = str(tipo_parcela).strip().lower()
    if t in mapa_texto:
        return mapa_texto[t]
    try:
        n = int(float(t))
        if n in [1, 2, 3, 6, 12]:
            return n
    except Exception:
        pass
    return 1


def calcular_parcelas_pagas(data_inicio, tipo_parcela, data_ref=None):
    if not data_inicio:
        return 0
    try:
        inicio = datetime.strptime(str(data_inicio), "%d-%m-%Y").date()
    except Exception:
        return 0
    hoje = data_ref if data_ref is not None else datetime.now().date()
    if hoje < inicio:
        return 0
    step = _months_for_tipo_parcela(tipo_parcela)
    months = (hoje.year - inicio.year) * 12 + (hoje.month - inicio.month)
    pagas = (months // step) + 1
    return max(0, pagas)


def atualizar_parcelas_pagas(banco=DB_FILE, tabela="contratos"):
    """
    Atualiza a coluna 'parcelas_pagas' com base em data_inicio e tipo_parcela.
    Nunca ultrapassa o total de numero_parcelas.
    """
    con = sqlite3.connect(banco)
    cur = con.cursor()
    try:
        cur.execute(f'PRAGMA table_info("{tabela}")')
        cols = [c[1] for c in cur.fetchall()]
        if "parcelas_pagas" not in cols:
            cur.execute(f'ALTER TABLE "{tabela}" ADD COLUMN "parcelas_pagas" INTEGER DEFAULT 0')

        cur.execute(f'SELECT rowid, data_inicio, tipo_parcela, numero_parcelas FROM "{tabela}"')
        linhas = cur.fetchall()
        for rowid, data_inicio, tipo_parcela, numero_parcelas in linhas:
            pagas = calcular_parcelas_pagas(data_inicio, tipo_parcela)
            try:
                if numero_parcelas is not None and str(numero_parcelas).strip() != "":
                    pagas = min(pagas, int(float(numero_parcelas)))
            except Exception:
                pass
            cur.execute(
                f'UPDATE "{tabela}" SET "parcelas_pagas"=? WHERE rowid=?',
                (int(pagas), rowid),
            )
        con.commit()
    finally:
        con.close()


def atualizar_parcelas_pagas_em_todas_tabelas(banco=DB_FILE):
    for t in listar_tabelas():
        cols = get_table_columns(t)
        if {"data_inicio", "tipo_parcela", "numero_parcelas"}.issubset(set(cols)):
            try:
                atualizar_parcelas_pagas(banco=banco, tabela=t)
            except Exception:
                pass


def mirror_db_to_excel():
    try:
        os.makedirs(EXPORT_DIR, exist_ok=True)
        outpath = os.path.join(EXPORT_DIR, "db_excel.xlsx")
        tables = listar_tabelas()
        with pd.ExcelWriter(outpath) as writer:
            all_dfs = []
            for t in tables:
                df = fetch_table(t)
                df.to_excel(writer, sheet_name=t[:31] if t else "sheet", index=False)
                if not df.empty:
                    dft = df.copy()
                    dft["__tabela_origem"] = t
                    all_dfs.append(dft)
            geral = pd.concat(all_dfs, ignore_index=True) if all_dfs else pd.DataFrame()
            geral.to_excel(writer, sheet_name="geral", index=False)
    except Exception:
        pass


def mirror_db_to_excel_only_geral():
    try:
        outpath = os.path.join(DATA_DIR, "db_excel.xlsx")
        all_dfs = []
        for t in listar_tabelas():
            df = fetch_table(t)
            if not df.empty:
                dft = df.copy()
                dft["__tabela_origem"] = t
                all_dfs.append(dft)
        geral = pd.concat(all_dfs, ignore_index=True) if all_dfs else pd.DataFrame()
        with pd.ExcelWriter(outpath) as writer:
            geral.to_excel(writer, sheet_name="geral", index=False)
    except Exception:
        pass


def update_cell(tablename, col, val, rowid):
    con = get_conn()
    cur = con.cursor()
    try:
        if col == "id":
            cur.execute(f'SELECT COUNT(1) FROM "{tablename}" WHERE id=? AND id<>?', (val, rowid))
            if cur.fetchone()[0] > 0:
                raise ValueError(f"Já existe um registro com id={val} na tabela {tablename}.")
        cur.execute(f'SELECT {col} FROM "{tablename}" WHERE id=?', (rowid,))
        old = cur.fetchone()
        oldval = old[0] if old else None
        cur.execute(f'UPDATE "{tablename}" SET {col}=? WHERE id=?', (val, rowid))
        con.commit()
        write_log_file({
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "tabela": tablename,
            "rowid": str(rowid),
            "coluna": col,
            "valor_antigo": None if oldval is None else str(oldval),
            "valor_novo": None if val is None else str(val),
            "usuario": CURRENT_USER,
            "acao": "UPDATE",
        })
        mirror_db_to_excel()
    finally:
        con.close()


def insert_row(tablename, values_dict):
    con = get_conn()
    cur = con.cursor()
    try:
        idval = values_dict.get("id")
        if idval and table_has_id(tablename, idval):
            raise ValueError(f"Já existe um registro com id={idval} na tabela {tablename}.")
        cols = list(values_dict.keys())
        vals = [values_dict[c] for c in cols]
        placeholders = ", ".join(["?" for _ in cols])
        colstr = ", ".join([f'"{c}"' for c in cols])
        cur.execute(f'INSERT INTO "{tablename}" ({colstr}) VALUES ({placeholders})', vals)
        con.commit()
        write_log_file({
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "tabela": tablename,
            "rowid": str(idval),
            "acao": "INSERT",
            "detalhes": values_dict,
            "usuario": CURRENT_USER,
        })
        mirror_db_to_excel()
        return idval
    finally:
        con.close()


def delete_row(tablename, rowid):
    con = get_conn()
    cur = con.cursor()
    try:
        cur.execute(f'SELECT * FROM "{tablename}" WHERE id=?', (rowid,))
        result = cur.fetchone()
        if result:
            cols = get_table_columns(tablename)
            rowdict = {cols[i]: result[i] for i in range(len(cols))}
            write_log_file({
                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "tabela": tablename,
                "rowid": str(rowid),
                "acao": "DELETE",
                "valor_antigo": rowdict,
                "usuario": CURRENT_USER,
            })
        cur.execute(f'DELETE FROM "{tablename}" WHERE id=?', (rowid,))
        con.commit()
        mirror_db_to_excel()
    finally:
        con.close()


def drop_table(tablename):
    con = get_conn()
    cur = con.cursor()
    try:
        cur.execute(f'DROP TABLE IF EXISTS "{tablename}"')
        con.commit()
        config.visual_cols.pop(tablename, None)
        config.col_types.pop(tablename, None)
        config.col_standardization.pop(tablename, None)
        config.save()
        write_log_file({
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "tabela": tablename,
            "acao": "DROP_TABLE",
            "usuario": CURRENT_USER,
        })
        mirror_db_to_excel()
    finally:
        con.close()


def criar_tabela_padrao(nome):
    con = get_conn()
    cur = con.cursor()
    cur.execute(f'''CREATE TABLE IF NOT EXISTS "{nome}" (
        id TEXT PRIMARY KEY,
        documento TEXT,
        empresa TEXT,
        valor_adquirido REAL,
        numero_parcelas INTEGER,
        data_inicio TEXT,
        data_fim TEXT,
        juros_anual REAL,
        juros_mensal REAL,
        parcela_automatica TEXT,
        parcelas TEXT,
        tipo_calculo INTEGER,
        tipo_parcela INTEGER,
        saldo_devedor REAL,
        saldo_devedor_com_juros REAL,
        tuplas TEXT
    )''')
    con.commit()
    con.close()


def ensure_export_dir():
    os.makedirs(EXPORT_DIR, exist_ok=True)


def export_dataframe(df, formats, base_folder_name=None, filename_base="report"):
    ensure_export_dir()
    tsfolder = base_folder_name if base_folder_name else datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    outdir = os.path.join(EXPORT_DIR, tsfolder)
    os.makedirs(outdir, exist_ok=True)
    if df is None or df.empty:
        return {"ok": False, "message": "DataFrame vazio"}
    paths = []
    if "csv" in formats:
        p = os.path.join(outdir, f"{filename_base}.csv")
        df.to_csv(p, index=False, encoding="utf-8")
        paths.append(p)
    if "json" in formats:
        p = os.path.join(outdir, f"{filename_base}.json")
        df.to_json(p, orient="records", force_ascii=False, date_unit="s")
        paths.append(p)
    if "excel" in formats:
        p = os.path.join(outdir, f"{filename_base}.xlsx")
        df.to_excel(p, index=False)
        paths.append(p)
    return {"ok": True, "paths": paths, "folder": outdir}


def import_file_to_table(filepath, tablename):
    ext = os.path.splitext(filepath)[1].lower()
    try:
        if ext in [".csv", ".txt"]:
            df = pd.read_csv(filepath, dtype=str)
        elif ext == ".json":
            df = pd.read_json(filepath, dtype=str)
        elif ext in [".xls", ".xlsx"]:
            df = pd.read_excel(filepath, dtype=str)
        else:
            return {"ok": False, "message": "Formato não suportado"}
    except Exception as e:
        return {"ok": False, "message": f"Erro ao ler arquivo: {e}"}

    cols = get_table_columns(tablename)
    con = get_conn()
    cur = con.cursor()
    inserted, updated = 0, 0
    try:
        for _, row in df.iterrows():
            rowdict = {c: (str(row.get(c, "")) if c in row.index else "") for c in cols}
            idval = rowdict.get("id")
            if idval and table_has_id(tablename, idval):
                set_clause = ", ".join([f"{c}=?" for c in cols if c != "id"])
                vals = [rowdict[c] for c in cols if c != "id"] + [idval]
                cur.execute(f'UPDATE "{tablename}" SET {set_clause} WHERE id=?', vals)
                updated += 1
                action = "IMPORT_UPDATE"
            else:
                placeholders = ", ".join(["?" for _ in cols])
                colstr = ", ".join([f'"{c}"' for c in cols])
                vals = [rowdict[c] for c in cols]
                cur.execute(f'INSERT INTO "{tablename}" ({colstr}) VALUES ({placeholders})', vals)
                inserted += 1
                action = "IMPORT_INSERT"
            write_log_file({
                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "acao": action,
                "tabela": tablename,
                "rowid": idval,
                "detalhes": rowdict,
                "usuario": CURRENT_USER,
            })
        con.commit()
        mirror_db_to_excel()
    except Exception as e:
        con.rollback()
        return {"ok": False, "message": f"Erro ao importar: {e}"}
    finally:
        con.close()
    return {"ok": True, "inserted": inserted, "updated": updated}


def format_number(x):
    try:
        return f"{float(x):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    except Exception:
        return str(x)


class UpdateScriptWorker(QThread):
    finished_signal = Signal(int, str)

    def run(self):
        import io
        import traceback
        from contextlib import redirect_stdout, redirect_stderr

        stdout_buf = io.StringIO()
        stderr_buf = io.StringIO()

        try:
            with redirect_stdout(stdout_buf), redirect_stderr(stderr_buf):
                from gerenciador_de_contratros_v3 import executar
                executar()
            returncode = 0
        except Exception:
            returncode = -1
            stderr_buf.write(traceback.format_exc())

        stdout = stdout_buf.getvalue()
        stderr = stderr_buf.getvalue()

        ts = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        logpath = os.path.join(LOGS_DIR, f"atualizar_output_{ts}.log")
        with open(logpath, "w", encoding="utf-8") as f:
            f.write("=== STDOUT ===\n" + stdout + "\n=== STDERR ===\n" + stderr)

        self.finished_signal.emit(returncode, logpath)


class FinanceManagerGUI(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Gestão Financeira - PySide6")
        self.resize(1400, 900)
        self.selected_tables = []
        self.selected_empresas = []
        self.graph_canvas = None
        self.graph_toolbar = None
        self._updating_table = False
        self._build_ui()
        self.show_home()

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)

        top = QHBoxLayout()
        root.addLayout(top)
        top.addWidget(QLabel("<h2>Gestão Financeira</h2>"))

        btns = [
            ("Início", self.show_home),
            ("Tabelas", self.show_tables),
            ("Importar", self.show_import_dialog),
            ("Exportar", self.show_export_dialog),
            ("Gráficos", self.show_graphs),
            ("Dia a dia", self.show_day_by_day),
            ("Relatórios", self.show_reports),
            ("Configurações", self.show_config),
            ("Selecionar DB", self.select_db_dialog),
            ("Atualizar", self.run_update_script),
        ]
        self.nav_buttons = {}
        for t, f in btns:
            b = QPushButton(t)
            b.clicked.connect(f)
            self.nav_buttons[t] = b
            top.addWidget(b)
        top.addStretch(1)
        top.addWidget(QLabel(f"Usuário: {CURRENT_USER}"))

        self.main_container = QWidget()
        self.main_layout = QVBoxLayout(self.main_container)
        root.addWidget(self.main_container)

    def clear_main(self):
        while self.main_layout.count():
            i = self.main_layout.takeAt(0)
            w = i.widget()
            if w:
                w.deleteLater()

    def show_home(self):
        self.clear_main()

        txt = QTextEdit()
        txt.setReadOnly(True)
        txt.setHtml("""
            <h3>Gestão Financeira</h3>

            <p>
                Aplicação destinada ao gerenciamento de contratos financeiros
                (empréstimos, financiamentos e operações similares), com suporte a
                auditoria, importação e exportação de dados, relatórios e visualização
                gráfica.
            </p>

            <h4>Descrição dos campos principais</h4>

            <ul>
                <li>
                    <b>tabela</b>:
                    banco ou tabela à qual o registro pertence.
                </li>
                <li>
                    <b>id</b>:
                    identificador único do contrato ou operação. Não pode se repetir.
                </li>
                <li>
                    <b>documento</b>:
                    número do contrato ou documento de referência.
                </li>
                <li>
                    <b>empresa</b>:
                    empresa vinculada ao contrato ou operação financeira.
                </li>
                <li>
                    <b>valor_adquirido</b>:
                    valor original contratado ou financiado.
                </li>
                <li>
                    <b>numero_parcelas</b>:
                    quantidade total de parcelas do contrato.
                </li>
                <li>
                    <b>data_inicio</b>:
                    data de início do contrato (DD-MM-AAAA).
                </li>
                <li>
                    <b>data_fim</b>:
                    data prevista para o encerramento do contrato.
                </li>
                <li>
                    <b>juros_anual</b>:
                    taxa de juros anual aplicada ao contrato.
                </li>
                <li>
                    <b>juros_mensal</b>:
                    taxa de juros mensal equivalente.
                </li>
                <li>
                    <b>parcela_automatica</b>:
                    indica se as parcelas são geradas automaticamente pelo sistema.
                </li>
                <li>
                    <b>tipo_calculo</b>:
                    define a metodologia de cálculo dos juros.
                </li>
                <li>
                    <b>tipo_parcela</b>:
                    define a periodicidade das parcelas.
                </li>
                <li>
                    <b>saldo_devedor</b>:
                    saldo restante sem considerar juros futuros (campo não editável).
                </li>
                <li>
                    <b>saldo_devedor_com_juros</b>:
                    saldo restante considerando juros futuros.
                </li>
                <li>
                    <b>parcelas</b>:
                    descritivo das parcelas geradas (campo informativo).
                </li>
                <li>
                    <b>tuplas</b>:
                    estrutura detalhada das parcelas, contendo:
                    parcela, data, empresa, banco, número da parcela,
                    juros e amortização.
                </li>
            </ul>
        """)
        self.main_layout.addWidget(txt)

    def show_tables(self):
        self.clear_main()
        splitter = QSplitter(Qt.Vertical)
        self.main_layout.addWidget(splitter)

        top_widget = QWidget()
        top_l = QVBoxLayout(top_widget)

        tables = listar_tabelas()
        tbl_box = QGroupBox("Selecione tabelas")
        tbl_l = QHBoxLayout(tbl_box)
        self.table_checks = {}
        for t in tables:
            cb = QCheckBox(t)
            cb.setChecked(t in self.selected_tables)
            cb.stateChanged.connect(self.update_table_display)
            self.table_checks[t] = cb
            tbl_l.addWidget(cb)
        top_l.addWidget(tbl_box)

        empresas = sorted({str(e) for t in tables for e in (fetch_table(t).get("empresa", pd.Series()).dropna().astype(str).unique())})
        emp_box = QGroupBox("Filtro por empresa")
        emp_l = QHBoxLayout(emp_box)
        self.empresa_checks = {}
        for e in empresas:
            cb = QCheckBox(e)
            cb.setChecked((e in self.selected_empresas) or (not self.selected_empresas))
            cb.stateChanged.connect(self.update_table_display)
            self.empresa_checks[e] = cb
            emp_l.addWidget(cb)
        top_l.addWidget(emp_box)

        controls = QHBoxLayout()
        b1 = QPushButton("Criar Tabela Padrão")
        b1.clicked.connect(self.create_table_dialog)
        b2 = QPushButton("Excluir Tabela")
        b2.clicked.connect(self.delete_table_dialog)
        b3 = QPushButton("+ Adicionar linha")
        b3.clicked.connect(self.add_row_dialog)
        b4 = QPushButton("Excluir linha selecionada")
        b4.clicked.connect(self.delete_selection)
        b5 = QPushButton("Mover linha para outra tabela")
        b5.clicked.connect(self.move_row_dialog)
        for b in [b1, b2, b3, b4, b5]:
            controls.addWidget(b)
        top_l.addLayout(controls)

        splitter.addWidget(top_widget)

        table_widget = QWidget()
        table_l = QVBoxLayout(table_widget)
        self.table = QTableWidget()
        self.table.setSortingEnabled(True)
        self.table.cellDoubleClicked.connect(self.cell_edit)
        table_l.addWidget(self.table)
        self.table_stats = QLabel()
        table_l.addWidget(self.table_stats)
        splitter.addWidget(table_widget)

        self.update_table_display()

    def update_table_display(self):
        if not hasattr(self, "table"):
            return
        self.selected_tables = [t for t, cb in self.table_checks.items() if cb.isChecked()]
        self.selected_empresas = [e for e, cb in self.empresa_checks.items() if cb.isChecked()] if hasattr(self, "empresa_checks") else []
        if not self.selected_tables:
            self.table.clear()
            self.table.setRowCount(0)
            self.table.setColumnCount(0)
            self.table_stats.setText("Selecione ao menos uma tabela.")
            return

        all_dfs = []
        for t in self.selected_tables:
            df = fetch_table(t)
            if self.selected_empresas and "empresa" in df.columns:
                df = df[df["empresa"].astype(str).isin(self.selected_empresas)]
            df["__tabela"] = t
            all_dfs.append(df)
        if not all_dfs:
            return
        concat_df = pd.concat(all_dfs, ignore_index=True)
        concat_df = concat_df.sort_values(["__tabela", "id"] if "id" in concat_df.columns else ["__tabela"])
        self.current_df = concat_df.reset_index(drop=True)

        cols = ["__tabela"]
        for t in self.selected_tables:
            for c in config.get_visual(t, list(fetch_table(t).columns)):
                if c in self.current_df.columns and c not in cols:
                    cols.append(c)

        self.visible_cols = cols
        self._updating_table = True
        self.table.setSortingEnabled(False)
        self.table.setColumnCount(len(cols))
        self.table.setRowCount(len(self.current_df))
        self.table.setHorizontalHeaderLabels(cols)
        for i, (_, row) in enumerate(self.current_df.iterrows()):
            for j, c in enumerate(cols):
                self.table.setItem(i, j, QTableWidgetItem(str(row.get(c, ""))))
        self.table.setSortingEnabled(True)
        self._updating_table = False

        def safe_sum(series):
            return pd.to_numeric(series.astype(str).str.replace(",", "."), errors="coerce").sum()

        infos = []
        if "id" in self.current_df.columns:
            infos.append(f"Total IDs: {self.current_df['id'].count()}")
        for f in ["valor_adquirido", "saldo_devedor", "saldo_devedor_com_juros"]:
            if f in self.current_df.columns:
                infos.append(f"Soma {f}: {format_number(safe_sum(self.current_df[f]))}")
        self.table_stats.setText(" | ".join(infos))

    def validate_value(self, tablename, col, value, is_initial=False):
        t = config.get_col_type(tablename, col)
        if t == "int" and value != "":
            try:
                int(value)
            except Exception:
                return False, "Valor deve ser inteiro", None
        elif t == "float" and value != "":
            if "," in value:
                return False, "Para float use ponto", None
            try:
                float(value)
            except Exception:
                return False, "Valor decimal inválido", None
        elif t == "date" and value != "":
            try:
                datetime.strptime(value, "%d-%m-%Y")
            except Exception:
                return False, "Data inválida (dd-mm-aaaa)", None

        std = config.get_col_standardization(tablename, col)
        if std.get("mode") == "fixed":
            allowed = std.get("values", [])
            if value == "" and is_initial:
                return True, "", value
            if value not in allowed:
                return False, f"Valor não permitido: {', '.join(allowed)}", None
        return True, "", value

    def cell_edit(self, row, col):
        if self._updating_table:
            return
        field = self.visible_cols[col]
        if field == "__tabela":
            return
        tablename = self.table.item(row, self.visible_cols.index("__tabela")).text()
        rowid = self.table.item(row, self.visible_cols.index("id")).text() if "id" in self.visible_cols else None
        old = self.table.item(row, col).text() if self.table.item(row, col) else ""

        d = QDialog(self)
        d.setWindowTitle(f"Editar {field}")
        l = QVBoxLayout(d)
        l.addWidget(QLabel(f"Novo valor para {field}:"))
        std = config.get_col_standardization(tablename, field)
        if std.get("mode") == "fixed":
            w = QComboBox()
            w.addItems(std.get("values", []))
            if old in std.get("values", []):
                w.setCurrentText(old)
        else:
            w = QLineEdit(old)
        l.addWidget(w)
        b = QPushButton("Salvar")
        l.addWidget(b)

        def save():
            new = w.currentText().strip() if isinstance(w, QComboBox) else w.text().strip()
            if field == "id" and new != rowid and table_has_id(tablename, new):
                QMessageBox.critical(self, "Erro", f"Já existe um registro com id={new} na tabela {tablename}.")
                return
            ok, msg, norm = self.validate_value(tablename, field, new)
            if not ok:
                QMessageBox.critical(self, "Erro", msg)
                return
            try:
                update_cell(tablename, field, norm, rowid)
                self.update_table_display()
                d.accept()
            except Exception as e:
                QMessageBox.critical(self, "Erro", str(e))

        b.clicked.connect(save)
        d.exec()

    def add_row_dialog(self):
        tables = self.selected_tables if self.selected_tables else listar_tabelas()
        if not tables:
            QMessageBox.warning(self, "Aviso", "Nenhuma tabela disponível.")
            return
        d = QDialog(self)
        d.setWindowTitle("Adicionar linha")
        layout = QVBoxLayout(d)

        combo = QComboBox()
        combo.addItems(tables)
        layout.addWidget(QLabel("Tabela:"))
        layout.addWidget(combo)

        form_widget = QWidget()
        form = QFormLayout(form_widget)
        layout.addWidget(form_widget)
        entries = {}

        def build_form():
            nonlocal entries
            while form.rowCount() > 0:
                form.removeRow(0)
            entries = {}
            t = combo.currentText()
            for c in get_table_columns(t):
                std = config.get_col_standardization(t, c)
                if std.get("mode") == "fixed":
                    w = QComboBox()
                    w.addItems(std.get("values", []))
                else:
                    w = QLineEdit()
                entries[c] = w
                label = c + (" *" if std.get("required", False) else "")
                form.addRow(QLabel(label), w)

        combo.currentTextChanged.connect(build_form)
        build_form()

        save_b = QPushButton("Salvar")
        layout.addWidget(save_b)

        def do_save():
            t = combo.currentText()
            cols = get_table_columns(t)
            values = {}
            for c, w in entries.items():
                values[c] = w.currentText().strip() if isinstance(w, QComboBox) else w.text().strip()

            missing = [c for c in cols if config.get_col_standardization(t, c).get("required", False) and str(values.get(c, "")).strip() == ""]
            if missing:
                QMessageBox.critical(self, "Erro", f"Campos obrigatórios: {', '.join(missing)}")
                return
            if not values.get("id"):
                QMessageBox.critical(self, "Erro", "ID é obrigatório.")
                return
            if table_has_id(t, values["id"]):
                QMessageBox.critical(self, "Erro", "ID já existe.")
                return

            for c in cols:
                ok, msg, norm = self.validate_value(t, c, values.get(c, ""), is_initial=True)
                if not ok:
                    QMessageBox.critical(self, "Erro", f"Coluna {c}: {msg}")
                    return
                values[c] = norm if norm is not None else ""

            try:
                insert_row(t, values)
                self.update_table_display()
                d.accept()
            except Exception as e:
                QMessageBox.critical(self, "Erro", str(e))

        save_b.clicked.connect(do_save)
        d.exec()

    def delete_selection(self):
        idx = self.table.currentRow() if hasattr(self, "table") else -1
        if idx < 0:
            QMessageBox.warning(self, "Aviso", "Selecione uma linha.")
            return
        tab = self.table.item(idx, self.visible_cols.index("__tabela")).text()
        rid = self.table.item(idx, self.visible_cols.index("id")).text() if "id" in self.visible_cols else ""
        if not rid:
            QMessageBox.critical(self, "Erro", "Linha sem ID.")
            return
        if QMessageBox.question(self, "Confirmação", "Deseja excluir esta linha?") == QMessageBox.Yes:
            delete_row(tab, rid)
            self.update_table_display()

    def move_row_dialog(self):
        idx = self.table.currentRow() if hasattr(self, "table") else -1
        if idx < 0:
            QMessageBox.warning(self, "Aviso", "Selecione uma linha.")
            return
        src = self.table.item(idx, self.visible_cols.index("__tabela")).text()
        rowid = self.table.item(idx, self.visible_cols.index("id")).text()
        dests = [t for t in listar_tabelas() if t != src]
        if not dests:
            QMessageBox.warning(self, "Aviso", "Sem tabela destino.")
            return

        d = QDialog(self)
        d.setWindowTitle("Mover linha")
        l = QFormLayout(d)
        dest_cb = QComboBox()
        dest_cb.addItems(dests)
        new_id = QLineEdit(rowid)
        l.addRow("Destino:", dest_cb)
        l.addRow("Novo ID:", new_id)
        b = QPushButton("Mover")
        l.addRow(b)

        def do_move():
            dest = dest_cb.currentText()
            nid = new_id.text().strip() or rowid
            if table_has_id(dest, nid):
                QMessageBox.critical(self, "Erro", f"ID {nid} já existe em {dest}")
                return
            row = self.current_df.iloc[idx].to_dict()
            values = {}
            dest_cols = get_table_columns(dest)
            for c in dest_cols:
                v = row.get(c, "")
                values[c] = "" if pd.isna(v) else v
            values["id"] = nid

            missing = [c for c in dest_cols if config.get_col_standardization(dest, c).get("required", False) and str(values.get(c, "")).strip() == ""]
            if missing:
                ask = QDialog(self)
                ask.setWindowTitle("Campos obrigatórios")
                fl = QFormLayout(ask)
                fill = {}
                for c in missing:
                    e = QLineEdit()
                    fill[c] = e
                    fl.addRow(c, e)
                okb = QPushButton("OK")
                fl.addRow(okb)

                def accept_fill():
                    for c, e in fill.items():
                        if not e.text().strip():
                            QMessageBox.critical(self, "Erro", f"Campo {c} obrigatório")
                            return
                        values[c] = e.text().strip()
                    ask.accept()

                okb.clicked.connect(accept_fill)
                if ask.exec() != QDialog.Accepted:
                    return

            insert_row(dest, values)
            delete_row(src, rowid)
            self.update_table_display()
            d.accept()

        b.clicked.connect(do_move)
        d.exec()

    def delete_table_dialog(self):
        tables = listar_tabelas()
        if not tables:
            QMessageBox.information(self, "Aviso", "Não há tabelas.")
            return
        t, ok = QInputDialogHelper.get_item(self, "Excluir Tabela", "Selecione a tabela:", tables)
        if ok and t:
            if QMessageBox.question(self, "Confirmar", f"Excluir tabela '{t}'?") == QMessageBox.Yes:
                drop_table(t)
                self.show_tables()

    def create_table_dialog(self):
        name, ok = QInputDialogHelper.get_text(self, "Nova Tabela", "Nome da tabela padrão:")
        if ok and name:
            criar_tabela_padrao(name)
            QMessageBox.information(self, "Pronto", f"Tabela '{name}' criada")
            self.show_tables()

    def show_import_dialog(self):
        fp, _ = QFileDialog.getOpenFileName(self, "Escolha o arquivo")
        if not fp:
            return
        tables = listar_tabelas()
        if not tables:
            QMessageBox.critical(self, "Erro", "Nenhuma tabela disponível.")
            return
        t, ok = QInputDialogHelper.get_item(self, "Importar", "Tabela destino:", tables)
        if not ok:
            return
        res = import_file_to_table(fp, t)
        if res.get("ok"):
            QMessageBox.information(self, "Importação", f"Insert: {res.get('inserted',0)} | Update: {res.get('updated',0)}")
            if hasattr(self, "table"):
                self.update_table_display()
        else:
            QMessageBox.critical(self, "Erro", res.get("message", "Falha"))

    def show_export_dialog(self):
        tables = listar_tabelas()
        if not tables:
            QMessageBox.critical(self, "Erro", "Nenhuma tabela disponível.")
            return
        d = QDialog(self)
        d.setWindowTitle("Exportar")
        l = QVBoxLayout(d)
        f_excel = QCheckBox("Excel")
        f_csv = QCheckBox("CSV")
        f_json = QCheckBox("JSON")
        f_excel.setChecked(True)
        for x in [f_excel, f_csv, f_json]:
            l.addWidget(x)

        l.addWidget(QLabel("Tabelas (vazio = todas):"))
        tbl_checks = {}
        for t in tables:
            cb = QCheckBox(t)
            l.addWidget(cb)
            tbl_checks[t] = cb

        b = QPushButton("Exportar")
        l.addWidget(b)

        def do_export():
            formats = []
            if f_excel.isChecked(): formats.append("excel")
            if f_csv.isChecked(): formats.append("csv")
            if f_json.isChecked(): formats.append("json")
            if not formats:
                QMessageBox.critical(self, "Erro", "Escolha ao menos um formato")
                return
            selected = [t for t, cb in tbl_checks.items() if cb.isChecked()] or tables
            ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            out = []
            for t in selected:
                res = export_dataframe(fetch_table(t), formats, base_folder_name=ts, filename_base=t)
                if res.get("ok"):
                    out.extend(res.get("paths", []))
            mirror_db_to_excel()
            if out:
                QMessageBox.information(self, "Exportado", f"Arquivos em: {os.path.join(EXPORT_DIR, ts)}")
                d.accept()
            else:
                QMessageBox.critical(self, "Erro", "Falha ao exportar")

        b.clicked.connect(do_export)
        d.exec()

    def select_db_dialog(self):
        global DB_FILE
        fp, _ = QFileDialog.getOpenFileName(self, "Selecione DB", filter="SQLite DB (*.db *.sqlite *.sqlite3);;Todos (*)")
        if not fp:
            return
        try:
            con = sqlite3.connect(fp)
            con.execute("SELECT name FROM sqlite_master WHERE type='table' LIMIT 1")
            con.close()
            DB_FILE = fp
            config.set_db_path(fp)
            QMessageBox.information(self, "Pronto", f"Banco selecionado: {fp}")
            self.show_tables()
        except Exception as e:
            QMessageBox.critical(self, "Erro", str(e))

    def show_config(self):
        self.clear_main()
        tabs = QTabWidget()
        self.main_layout.addWidget(tabs)
        tables = listar_tabelas()

        def clear_layout(layout):
            while layout.count():
                item = layout.takeAt(0)
                widget = item.widget()
                child_layout = item.layout()
                if widget:
                    widget.deleteLater()
                elif child_layout:
                    clear_layout(child_layout)

        # visual
        visual = QWidget(); vl = QVBoxLayout(visual)
        vc_table = QComboBox(); vc_table.addItems(["*"] + tables)
        vc_list = QListWidget()
        vl.addWidget(QLabel("Tabela:")); vl.addWidget(vc_table); vl.addWidget(vc_list)
        save_visual = QPushButton("Salvar")
        vl.addWidget(save_visual)

        def load_visual():
            vc_list.clear()
            t = vc_table.currentText()
            cols = get_table_columns(tables[0]) if tables else []
            if t != "*":
                cols = get_table_columns(t)
            selected = config.visual_cols.get(t, cols)
            for c in cols:
                it = QListWidgetItem(c)
                it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
                it.setCheckState(Qt.Checked if c in selected else Qt.Unchecked)
                vc_list.addItem(it)

        def save_visual_fn():
            t = vc_table.currentText()
            cols = [vc_list.item(i).text() for i in range(vc_list.count()) if vc_list.item(i).checkState() == Qt.Checked]
            config.set_visual(t, cols)
            QMessageBox.information(self, "Pronto", "Configuração salva")

        vc_table.currentTextChanged.connect(load_visual)
        save_visual.clicked.connect(save_visual_fn)
        load_visual()
        tabs.addTab(visual, "Visualização")

        # report
        report = QWidget(); rl = QVBoxLayout(report)
        report_list = QListWidget()
        allcols = get_table_columns(tables[0]) if tables else []
        for c in allcols:
            it = QListWidgetItem(c)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if c in config.report_cols else Qt.Unchecked)
            report_list.addItem(it)
        rl.addWidget(report_list)
        save_report = QPushButton("Salvar")
        rl.addWidget(save_report)

        def save_report_fn():
            cols = [report_list.item(i).text() for i in range(report_list.count()) if report_list.item(i).checkState() == Qt.Checked]
            config.set_report(cols)
            QMessageBox.information(self, "Pronto", "Relatório salvo")

        save_report.clicked.connect(save_report_fn)
        tabs.addTab(report, "Relatório")

        # types
        types = QWidget(); tl = QVBoxLayout(types)
        type_table = QComboBox(); type_table.addItems(["*"] + tables)
        type_scroll = QScrollArea()
        type_scroll.setWidgetResizable(True)
        type_form_widget = QWidget()
        type_form_layout = QFormLayout(type_form_widget)
        type_scroll.setWidget(type_form_widget)
        type_widgets = {}
        save_types = QPushButton("Salvar Tipos")
        tl.addWidget(type_table); tl.addWidget(type_scroll); tl.addWidget(save_types)

        def load_types():
            clear_layout(type_form_layout)
            type_widgets.clear()
            t = type_table.currentText()
            cols = []
            if t == "*":
                for tb in listar_tabelas():
                    for c in get_table_columns(tb):
                        if c not in cols:
                            cols.append(c)
            else:
                cols = get_table_columns(t)
            for c in cols:
                cb = QComboBox()
                cb.addItems(["text", "int", "float", "date"])
                cb.setCurrentText(config.get_col_type(t, c))
                type_form_layout.addRow(QLabel(c), cb)
                type_widgets[c] = cb

        def save_types_fn():
            t = type_table.currentText()
            if not t:
                return
            for c, cb in type_widgets.items():
                config.set_col_type(t, c, cb.currentText())
            QMessageBox.information(self, "Pronto", "Tipos salvos")

        type_table.currentTextChanged.connect(load_types)
        save_types.clicked.connect(save_types_fn)
        load_types()
        tabs.addTab(types, "Tipos de Coluna")

        # standardization
        std = QWidget(); sl = QVBoxLayout(std)
        std_table = QComboBox(); std_table.addItems(["*"] + tables)
        std_scroll = QScrollArea()
        std_scroll.setWidgetResizable(True)
        std_form_widget = QWidget()
        std_form_layout = QVBoxLayout(std_form_widget)
        std_scroll.setWidget(std_form_widget)
        std_widgets = {}
        save_std = QPushButton("Salvar Padronização")
        sl.addWidget(std_table); sl.addWidget(std_scroll); sl.addWidget(save_std)

        def load_std():
            clear_layout(std_form_layout)
            std_widgets.clear()
            t = std_table.currentText()
            cols = []
            if t == "*":
                for tb in listar_tabelas():
                    for c in get_table_columns(tb):
                        if c not in cols:
                            cols.append(c)
            else:
                cols = get_table_columns(t)
            for c in cols:
                row = QGroupBox(c)
                row_l = QHBoxLayout(row)
                mode = QComboBox(); mode.addItems(["free", "fixed"])
                conf = config.get_col_standardization(t, c)
                mode.setCurrentText(conf.get("mode", "free"))
                row_l.addWidget(QLabel("Modo"))
                row_l.addWidget(mode)
                vals = QLineEdit(",".join(conf.get("values", [])))
                row_l.addWidget(QLabel("Valores (,)"))
                row_l.addWidget(vals)
                req = QCheckBox(); req.setChecked(conf.get("required", False))
                row_l.addWidget(QLabel("Obrigatório"))
                row_l.addWidget(req)
                std_form_layout.addWidget(row)
                std_widgets[c] = (mode, vals, req)
            std_form_layout.addStretch(1)

        def save_std_fn():
            t = std_table.currentText()
            for c, widgets in std_widgets.items():
                mode = widgets[0].currentText()
                vals = [x.strip() for x in widgets[1].text().split(",") if x.strip()] if mode == "fixed" else []
                req = widgets[2].isChecked()
                config.set_col_standardization(t, c, mode, vals, req)
                if t == "*":
                    for tb in listar_tabelas():
                        cols = get_table_columns(tb)
                        if c in cols and not (tb in config.col_standardization and c in config.col_standardization.get(tb, {})):
                            config.set_col_standardization(tb, c, mode, vals, req)
            QMessageBox.information(self, "Pronto", "Padronização salva")

        std_table.currentTextChanged.connect(load_std)
        save_std.clicked.connect(save_std_fn)
        load_std()
        tabs.addTab(std, "Padronização")

        # db
        db = QWidget(); dl = QVBoxLayout(db)
        dl.addWidget(QLabel(f"DB atual: {DB_FILE}"))
        rb = QPushButton("Resetar para DB padrão")
        dl.addWidget(rb)

        def reset_db():
            global DB_FILE
            DB_FILE = DEFAULT_DB
            config.set_db_path("")
            QMessageBox.information(self, "Pronto", "Retornou ao DB padrão")
            self.show_config()

        rb.clicked.connect(reset_db)
        tabs.addTab(db, "Banco de Dados")

    def show_reports(self):
        self.clear_main()
        lay = QVBoxLayout()
        w = QWidget(); w.setLayout(lay)
        self.main_layout.addWidget(w)
        btns = QHBoxLayout()
        lay.addLayout(btns)
        self.report_text = QTextEdit(); self.report_text.setReadOnly(True)
        lay.addWidget(self.report_text)
        b1 = QPushButton("Por empresa")
        b2 = QPushButton("Por banco")
        b3 = QPushButton("Geral")
        btns.addWidget(b1); btns.addWidget(b2); btns.addWidget(b3)
        b1.clicked.connect(lambda: self.show_report_mode("empresa"))
        b2.clicked.connect(lambda: self.show_report_mode("banco"))
        b3.clicked.connect(lambda: self.show_report_mode("geral"))

    def show_report_mode(self, mode):
        tables = listar_tabelas()
        allcols = get_table_columns(tables[0]) if tables else []
        selcols = config.get_report([c for c in allcols if c != "id"])

        def safe_sum(series):
            return pd.to_numeric(series.astype(str).str.replace(",", "."), errors="coerce").sum()

        def safe_mean(series):
            return pd.to_numeric(series.astype(str).str.replace(",", "."), errors="coerce").mean()

        def is_num_col(series):
            nums = pd.to_numeric(series.astype(str).str.replace(",", "."), errors="coerce")
            return nums.notnull().sum() > 0

        text = ""
        if mode == "empresa":
            dfs = []
            for t in tables:
                df = fetch_table(t)
                if not df.empty:
                    df["banco"] = t
                    dfs.append(df)
            if dfs:
                bigdf = pd.concat(dfs, ignore_index=True)
                if "empresa" in bigdf.columns:
                    for emp, dfg in bigdf.groupby("empresa"):
                        if str(emp).strip() == "":
                            continue
                        text += f"Empresa: {emp}\n"
                        for c in selcols:
                            if c in dfg.columns and c != "id" and is_num_col(dfg[c]):
                                text += f"  {c}: soma={format_number(safe_sum(dfg[c]))}, média={format_number(safe_mean(dfg[c]))}\n"
                        text += "\n"
        elif mode == "banco":
            for t in tables:
                df = fetch_table(t)
                if df.empty:
                    continue
                text += f"Banco: {t}\n"
                for c in selcols:
                    if c in df.columns and c != "id" and is_num_col(df[c]):
                        text += f"  {c}: soma={format_number(safe_sum(df[c]))}, média={format_number(safe_mean(df[c]))}\n"
                text += "\n"
        else:
            dfs = [fetch_table(t) for t in tables]
            if dfs:
                big = pd.concat(dfs, ignore_index=True)
                text += "Geral:\n"
                for c in selcols:
                    if c in big.columns and c != "id" and is_num_col(big[c]):
                        text += f"  {c}: soma={format_number(safe_sum(big[c]))}, média={format_number(safe_mean(big[c]))}\n"

        self.report_text.setPlainText(text)

    def _parse_tuplas_field(self, val):
        if val is None:
            return []
        if isinstance(val, list):
            return val
        s = str(val).strip()
        if s == "" or s.lower() == "nan":
            return []
        try:
            parsed = ast.literal_eval(s)
            if isinstance(parsed, (list, tuple)):
                return list(parsed)
        except Exception:
            try:
                s2 = s.replace("“", '"').replace("”", '"').replace("'", '"')
                parsed = ast.literal_eval(s2)
                if isinstance(parsed, (list, tuple)):
                    return list(parsed)
            except Exception:
                return []
        return []

    def show_graphs(self):
        self.clear_main()
        root = QVBoxLayout()
        holder = QWidget(); holder.setLayout(root)
        self.main_layout.addWidget(holder)

        cfg = QGridLayout()
        root.addLayout(cfg)
        banks = listar_tabelas()

        cfg.addWidget(QLabel("Bancos:"), 0, 0)
        self.graph_bank_vars = {}
        bwrap = QWidget(); bl = QHBoxLayout(bwrap)
        for b in banks:
            cb = QCheckBox(b)
            cb.stateChanged.connect(self._update_graph_companies_and_range)
            self.graph_bank_vars[b] = cb
            bl.addWidget(cb)
        cfg.addWidget(bwrap, 1, 0)

        cfg.addWidget(QLabel("Empresas:"), 0, 1)
        self.company_wrap = QWidget(); self.company_layout = QHBoxLayout(self.company_wrap)
        self.graph_company_vars = {}
        cfg.addWidget(self.company_wrap, 1, 1)

        metric_box = QGroupBox("Métrica")
        ml = QVBoxLayout(metric_box)
        self.metric_buttons = {
            "parcelas": QRadioButton("Soma das parcelas"),
            "amortizacao": QRadioButton("Soma da amortização"),
            "juros": QRadioButton("Soma dos juros"),
        }
        self.metric_buttons["parcelas"].setChecked(True)
        for b in self.metric_buttons.values():
            ml.addWidget(b)
        cfg.addWidget(metric_box, 2, 0)

        grp_box = QGroupBox("Agregação")
        gl = QVBoxLayout(grp_box)
        self.group_buttons = {
            "por_empresa": QRadioButton("Por empresa"),
            "por_banco": QRadioButton("Por banco"),
            "tudo": QRadioButton("Tudo"),
        }
        self.group_buttons["por_empresa"].setChecked(True)
        for b in self.group_buttons.values():
            gl.addWidget(b)
        cfg.addWidget(grp_box, 2, 1)

        now = datetime.now()
        self.start_month = QSpinBox(); self.start_month.setRange(1, 12); self.start_month.setValue(now.month)
        self.end_month = QSpinBox(); self.end_month.setRange(1, 12); self.end_month.setValue(now.month)
        self.start_year = QSpinBox(); self.start_year.setRange(1900, 2500); self.start_year.setValue(now.year)
        self.end_year = QSpinBox(); self.end_year.setRange(1900, 2500); self.end_year.setValue(now.year)
        period = QHBoxLayout()
        period.addWidget(QLabel("Início m/ano")); period.addWidget(self.start_month); period.addWidget(self.start_year)
        period.addWidget(QLabel("Fim m/ano")); period.addWidget(self.end_month); period.addWidget(self.end_year)
        root.addLayout(period)

        actions = QHBoxLayout()
        u = QPushButton("Atualizar empresas / período")
        g = QPushButton("Gerar Gráfico")
        u.clicked.connect(self._update_graph_companies_and_range)
        g.clicked.connect(self._generate_graph)
        actions.addWidget(u); actions.addWidget(g)
        root.addLayout(actions)

        self.graph_area = QVBoxLayout()
        root.addLayout(self.graph_area)

    def _update_graph_companies_and_range(self):
        selected = [b for b, cb in self.graph_bank_vars.items() if cb.isChecked()]
        for i in reversed(range(self.company_layout.count())):
            w = self.company_layout.itemAt(i).widget()
            if w:
                w.deleteLater()
        self.graph_company_vars = {}
        all_companies, all_dates = set(), []
        for b in selected:
            df = fetch_table(b)
            if "tuplas" not in df.columns:
                continue
            for _, row in df.iterrows():
                for t in self._parse_tuplas_field(row.get("tuplas")):
                    try:
                        empresa = str(t[2]) if len(t) > 2 else ""
                        date_str = t[1] if len(t) > 1 else None
                        all_companies.add(empresa)
                        if date_str:
                            all_dates.append(datetime.strptime(date_str, "%d-%m-%Y"))
                    except Exception:
                        continue
        for c in sorted([x for x in all_companies if x.strip()]):
            cb = QCheckBox(c); cb.setChecked(True)
            self.company_layout.addWidget(cb)
            self.graph_company_vars[c] = cb

        if all_dates:
            mn, mx = min(all_dates), max(all_dates)
            self.start_month.setValue(mn.month); self.start_year.setValue(mn.year)
            self.end_month.setValue(mx.month); self.end_year.setValue(mx.year)

    def _generate_graph(self):
        selected_banks = [b for b, cb in self.graph_bank_vars.items() if cb.isChecked()]
        if not selected_banks:
            QMessageBox.critical(self, "Erro", "Selecione ao menos um banco")
            return
        selected_companies = [c for c, cb in self.graph_company_vars.items() if cb.isChecked()]
        if not selected_companies:
            QMessageBox.critical(self, "Erro", "Selecione ao menos uma empresa")
            return

        metric = next((k for k, b in self.metric_buttons.items() if b.isChecked()), "parcelas")
        grouping = next((k for k, b in self.group_buttons.items() if b.isChecked()), "por_empresa")
        sy, sm = self.start_year.value(), self.start_month.value()
        ey, em = self.end_year.value(), self.end_month.value()
        start_dt = datetime(sy, sm, 1)
        end_dt = datetime(ey + 1, 1, 1) if em == 12 else datetime(ey, em + 1, 1)

        agg, groups = {}, set()
        for b in selected_banks:
            df = fetch_table(b)
            if "tuplas" not in df.columns:
                continue
            for _, row in df.iterrows():
                for t in self._parse_tuplas_field(row.get("tuplas")):
                    try:
                        valor_pago = float(t[0]) if t[0] is not None else 0.0
                        dt = datetime.strptime(t[1], "%d-%m-%Y")
                        empresa = str(t[2])
                        amortizacao = float(t[5]) if len(t) > 5 and t[5] is not None else 0.0
                        juros = valor_pago - amortizacao
                    except Exception:
                        continue
                    if not (start_dt <= dt < end_dt) or empresa not in selected_companies:
                        continue
                    g = empresa if grouping == "por_empresa" else b if grouping == "por_banco" else "TOTAL"
                    groups.add(g)
                    k = (dt.year, dt.month)
                    agg.setdefault(k, {}).setdefault(g, 0.0)
                    agg[k][g] += valor_pago if metric == "parcelas" else amortizacao if metric == "amortizacao" else juros

        if not agg:
            QMessageBox.information(self, "Aviso", "Nenhum dado para os filtros")
            return

        keys_sorted = sorted(agg.keys())
        index = [datetime(y, m, 1) for y, m in keys_sorted]
        data = {g: [] for g in sorted(groups)}
        for k in keys_sorted:
            for g in sorted(groups):
                data[g].append(agg.get(k, {}).get(g, 0.0))
        plot_df = pd.DataFrame(data, index=index)

        while self.graph_area.count():
            item = self.graph_area.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

        fig, ax = plt.subplots(figsize=(11, 5.5))
        lines = []
        for c in plot_df.columns:
            line, = ax.plot(plot_df.index, plot_df[c], marker="o", label=c)
            lines.append(line)
        ax.set_title({"parcelas": "Soma das parcelas por mês", "amortizacao": "Soma da amortização por mês", "juros": "Soma dos juros por mês"}.get(metric, "Gráfico"))
        ax.set_xlabel("Data (mês)")
        ax.set_ylabel("Valor (R$)")
        ax.grid(True, linestyle="--", alpha=0.6)
        ax.legend()
        fig.autofmt_xdate()

        canvas = FigureCanvas(fig)
        toolbar = NavigationToolbar(canvas, self)
        self.graph_area.addWidget(toolbar)
        self.graph_area.addWidget(canvas)

        if MPLCURSORS_AVAILABLE:
            try:
                cursor = mplcursors.cursor(lines, hover=True)

                @cursor.connect("add")
                def on_add(sel):
                    ix = int(round(sel.index)) if hasattr(sel, "index") else None
                    y = sel.target[1]
                    if ix is not None and 0 <= ix < len(plot_df.index):
                        dt = plot_df.index[ix]
                        sel.annotation.set_text(f"{sel.artist.get_label()}\n{dt.strftime('%b %Y')}\nR$ {y:,.2f}")
                    else:
                        sel.annotation.set_text(f"{sel.artist.get_label()}\nR$ {y:,.2f}")
            except Exception:
                pass

    def show_day_by_day(self):
        self.clear_main()
        splitter = QSplitter(Qt.Horizontal)
        self.main_layout.addWidget(splitter)

        # LEFT SIDE — tabela dia a dia
        left = QWidget()
        left_l = QVBoxLayout(left)
        left_l.addWidget(QLabel("<b>Vencimentos do mês (dia a dia)</b>"))

        self.day_list_table = QTableWidget()
        self.day_list_table.setColumnCount(5)
        self.day_list_table.setHorizontalHeaderLabels(
            ["Empréstimo", "Banco", "Empresa", "Vencimento", "Valor"]
        )
        self.day_list_table.setSortingEnabled(True)
        self.day_list_table.horizontalHeader().setStretchLastSection(True)

        left_l.addWidget(self.day_list_table)

        self.day_total_label = QLabel("Total no mês: 0")
        left_l.addWidget(self.day_total_label)

        # RIGHT SIDE — filtros + gráfico
        right = QWidget()
        right_l = QVBoxLayout(right)

        controls = QHBoxLayout()
        controls.addWidget(QLabel("Mês:"))

        self.day_month_cb = QComboBox()
        self.day_month_cb.addItems([f"{m:02d}" for m in range(1, 13)])
        self.day_month_cb.setCurrentText(datetime.now().strftime("%m"))
        controls.addWidget(self.day_month_cb)

        controls.addWidget(QLabel("Ano:"))
        self.day_year_sb = QSpinBox()
        self.day_year_sb.setRange(1900, 2500)
        self.day_year_sb.setValue(datetime.now().year)
        controls.addWidget(self.day_year_sb)

        refresh_btn = QPushButton("Atualizar")
        controls.addWidget(refresh_btn)
        controls.addStretch(1)
        right_l.addLayout(controls)

        metric_box = QGroupBox("Métrica do gráfico")
        metric_l = QHBoxLayout(metric_box)
        self.day_metric_buttons = {
            "total": QRadioButton("Total"),
            "amortizacao": QRadioButton("Amortização"),
            "juros": QRadioButton("Juros"),
        }
        self.day_metric_buttons["total"].setChecked(True)
        for b in self.day_metric_buttons.values():
            metric_l.addWidget(b)
        right_l.addWidget(metric_box)

        self.day_bank_group = QGroupBox("Filtrar por banco")
        self.day_bank_layout = QHBoxLayout(self.day_bank_group)
        right_l.addWidget(self.day_bank_group)

        self.day_company_group = QGroupBox("Filtrar por empresa")
        self.day_company_layout = QHBoxLayout(self.day_company_group)
        right_l.addWidget(self.day_company_group)

        self.day_graph_layout = QVBoxLayout()
        right_l.addLayout(self.day_graph_layout)
        from PySide6.QtWidgets import QSizePolicy
        placeholder = QWidget()
        placeholder.setSizePolicy(
            QSizePolicy.Expanding,
            QSizePolicy.Expanding
        )
        self.day_graph_layout.addWidget(placeholder)

        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 4)

        refresh_btn.clicked.connect(self._update_day_by_day)
        self.day_month_cb.currentTextChanged.connect(self._update_day_by_day)
        self.day_year_sb.valueChanged.connect(self._update_day_by_day)
        for rb in self.day_metric_buttons.values():
            rb.toggled.connect(self._update_day_by_day)

        self._refresh_day_by_day_filters()
        self._update_day_by_day()

    def _refresh_day_by_day_filters(self):
        for layout in (self.day_bank_layout, self.day_company_layout):
            for i in reversed(range(layout.count())):
                w = layout.itemAt(i).widget()
                if w:
                    w.deleteLater()

        self.day_bank_vars = {}
        self.day_company_vars = {}

        banks = listar_tabelas()
        companies = set()

        for bank in banks:
            cb = QCheckBox(bank)
            cb.setChecked(True)
            cb.stateChanged.connect(self._update_day_by_day)
            self.day_bank_vars[bank] = cb
            self.day_bank_layout.addWidget(cb)

            df = fetch_table(bank)
            if "tuplas" not in df.columns:
                continue

            for _, row in df.iterrows():
                for t in self._parse_tuplas_field(row.get("tuplas")):
                    if len(t) > 2 and t[2]:
                        companies.add(str(t[2]).strip())

        for company in sorted(companies):
            cb = QCheckBox(company)
            cb.setChecked(True)
            cb.stateChanged.connect(self._update_day_by_day)
            self.day_company_vars[company] = cb
            self.day_company_layout.addWidget(cb)

        self.day_bank_layout.addStretch(1)
        self.day_company_layout.addStretch(1)

    def _update_day_by_day(self):
        if not hasattr(self, "day_list_table"):
            return

        sel_month = int(self.day_month_cb.currentText())
        sel_year = int(self.day_year_sb.value())
        metric = next(k for k, rb in self.day_metric_buttons.items() if rb.isChecked())

        selected_banks = [
            b for b, cb in self.day_bank_vars.items() if cb.isChecked()
        ]
        selected_companies = [
            c for c, cb in self.day_company_vars.items() if cb.isChecked()
        ]

        rows = []

        for bank in selected_banks:
            df = fetch_table(bank)
            if df.empty or "tuplas" not in df.columns:
                continue

            for _, row in df.iterrows():
                emprestimo = str(row.get("id", ""))

                for t in self._parse_tuplas_field(row.get("tuplas")):
                    try:
                        valor_total = float(t[0]) if t[0] else 0.0
                        dt = datetime.strptime(str(t[1]), "%d-%m-%Y")
                        empresa = str(t[2]).strip() if len(t) > 2 else ""
                        amortizacao = float(t[5]) if len(t) > 5 and t[5] else 0.0
                        juros = valor_total - amortizacao
                    except Exception:
                        continue

                    if dt.year != sel_year or dt.month != sel_month:
                        continue
                    if selected_companies and empresa not in selected_companies:
                        continue

                    valor = (
                        valor_total if metric == "total"
                        else amortizacao if metric == "amortizacao"
                        else juros
                    )

                    rows.append({
                        "emprestimo": emprestimo,
                        "banco": bank,
                        "empresa": empresa,
                        "data": dt,
                        "valor": valor,
                    })

        rows.sort(key=lambda x: (x["data"], x["banco"], x["empresa"], x["emprestimo"]))

        self.day_list_table.setSortingEnabled(False)
        self.day_list_table.setRowCount(len(rows))

        total_valor = 0.0

        for i, r in enumerate(rows):
            self.day_list_table.setItem(i, 0, QTableWidgetItem(r["emprestimo"]))
            self.day_list_table.setItem(i, 1, QTableWidgetItem(r["banco"]))
            self.day_list_table.setItem(i, 2, QTableWidgetItem(r["empresa"]))
            self.day_list_table.setItem(
                i, 3, QTableWidgetItem(r["data"].strftime("%d-%m-%Y"))
            )

            item_valor = QTableWidgetItem()
            item_valor.setData(Qt.ItemDataRole.EditRole, float(r["valor"]))
            item_valor.setText(f'R$ {r["valor"]:,.2f}')
            item_valor.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.day_list_table.setItem(i, 4, item_valor)

            total_valor += float(r["valor"])

        self.day_list_table.setSortingEnabled(True)
        self.day_total_label.setText(
            f"Vencimentos no mês: {len(rows)} | Total: R$ {total_valor:,.2f}"
        )

        # ===== GRÁFICO =====
        from calendar import monthrange

        ndays = monthrange(sel_year, sel_month)[1]
        day_values = {d: 0.0 for d in range(1, ndays + 1)}

        for r in rows:
            day_values[r["data"].day] += r["valor"]

        while self.day_graph_layout.count():
            w = self.day_graph_layout.takeAt(0).widget()
            if w:
                w.deleteLater()

        fig, ax = plt.subplots(figsize=(9.5, 5.2))
        xs = list(day_values.keys())
        ys = [day_values[d] for d in xs]

        bars = ax.bar(xs, ys)
        ax.set_title(f"Vencimentos {sel_month:02d}/{sel_year} ({metric})")
        ax.set_xlabel("Dia do mês")
        ax.set_ylabel("Valor (R$)")
        ax.set_xticks(xs)
        ax.grid(axis="y", linestyle="--", alpha=0.4)

        if MPLCURSORS_AVAILABLE:
            try:
                cursor = mplcursors.cursor(bars, hover=True)

                @cursor.connect("add")
                def _on_add(sel):
                    dia = xs[int(sel.index)]
                    val = ys[int(sel.index)]
                    sel.annotation.set_text(f"Dia {dia:02d}\nR$ {val:,.2f}")
            except Exception:
                pass

        canvas = FigureCanvas(fig)
        toolbar = NavigationToolbar(canvas, self)
        self.day_graph_layout.addWidget(toolbar)
        self.day_graph_layout.addWidget(canvas)

    def run_update_script(self):
        btn = self.nav_buttons.get("Atualizar")
        if btn:
            btn.setEnabled(False)
            btn.setText("Atualizando...")
        self.worker = UpdateScriptWorker()

        def done(code, logpath):
            if btn:
                btn.setEnabled(True)
                btn.setText("Atualizar")
            if code == 0:
                QMessageBox.information(self, "Atualização concluída", f"Script executado com sucesso.\nLog: {logpath}")
            else:
                QMessageBox.critical(self, "Atualização com erro", f"Código: {code}\nLog: {logpath}")
            atualizar_parcelas_pagas_em_todas_tabelas(DB_FILE)
            mirror_db_to_excel()
            try:
                self.show_tables()
            except Exception:
                pass

        self.worker.finished_signal.connect(done)
        self.worker.start()


class QInputDialogHelper:
    @staticmethod
    def get_text(parent, title, label):
        d = QDialog(parent)
        d.setWindowTitle(title)
        l = QVBoxLayout(d)
        l.addWidget(QLabel(label))
        e = QLineEdit()
        l.addWidget(e)
        ok = QPushButton("OK")
        l.addWidget(ok)
        result = {"ok": False, "text": ""}

        def accept():
            result["ok"] = True
            result["text"] = e.text().strip()
            d.accept()

        ok.clicked.connect(accept)
        d.exec()
        return result["text"], result["ok"]

    @staticmethod
    def get_item(parent, title, label, items):
        d = QDialog(parent)
        d.setWindowTitle(title)
        l = QVBoxLayout(d)
        l.addWidget(QLabel(label))
        cb = QComboBox(); cb.addItems(items)
        l.addWidget(cb)
        ok = QPushButton("OK")
        l.addWidget(ok)
        result = {"ok": False, "value": ""}

        def accept():
            result["ok"] = True
            result["value"] = cb.currentText()
            d.accept()

        ok.clicked.connect(accept)
        d.exec()
        return result["value"], result["ok"]


if __name__ == "__main__":
    try:
        copy_db_backup()
        mirror_db_to_excel_only_geral()
        atualizar_parcelas_pagas_em_todas_tabelas(DB_FILE)
    except Exception:
        pass

    try:
        con = sqlite3.connect(DB_FILE)
        con.close()
    except Exception:
        DB_FILE = DEFAULT_DB

    app = QApplication(sys.argv)
    app.setStyleSheet("""
        QWidget {
            background: #111827;
            color: #E5E7EB;
            font-size: 13px;
        }
        QMainWindow { background: #0B1220; }
        QLabel { color: #E5E7EB; }
        QLineEdit, QTextEdit, QComboBox, QSpinBox, QListWidget {
            background: #1F2937;
            color: #F9FAFB;
            border: 1px solid #374151;
            border-radius: 8px;
            padding: 6px;
            selection-background-color: #3B82F6;
            selection-color: #FFFFFF;
        }
        QPushButton {
            padding: 8px 14px;
            border-radius: 8px;
            border: 1px solid #1D4ED8;
            background: #2563EB;
            color: #FFFFFF;
            font-weight: 600;
        }
        QPushButton:hover { background: #1D4ED8; }
        QPushButton:disabled { background: #374151; border-color: #374151; color: #9CA3AF; }
        QCheckBox, QRadioButton { spacing: 8px; color: #E5E7EB; }
        QGroupBox {
            border: 1px solid #374151;
            border-radius: 10px;
            margin-top: 8px;
            padding: 10px;
            font-weight: 600;
            color: #F3F4F6;
        }
        QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; }
        QTabWidget::pane {
            border: 1px solid #374151;
            border-radius: 8px;
            background: #111827;
        }
        QTabBar::tab {
            background: #1F2937;
            color: #D1D5DB;
            padding: 8px 14px;
            margin-right: 4px;
            border-top-left-radius: 8px;
            border-top-right-radius: 8px;
        }
        QTabBar::tab:selected { background: #2563EB; color: #FFFFFF; }
        QTableWidget {
            background: #0F172A;
            alternate-background-color: #111827;
            color: #E5E7EB;
            gridline-color: #334155;
            selection-background-color: #1D4ED8;
            selection-color: #FFFFFF;
            border: 1px solid #374151;
            border-radius: 8px;
        }
        QHeaderView::section {
            background: #1E293B;
            color: #F8FAFC;
            border: 0;
            border-right: 1px solid #334155;
            padding: 6px;
            font-weight: 600;
        }
        QScrollArea { border: none; }
    """)
    win = FinanceManagerGUI()
    win.show()
    sys.exit(app.exec())