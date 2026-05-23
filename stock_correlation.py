"""
台積電(2330) vs 廣達(2382) 股價關聯性分析
資料來源：FinMind
資料庫：SQL Server
"""

import os
import io
import base64
import pandas as pd
import matplotlib
matplotlib.use('Agg')  # headless server — no display needed
import matplotlib.pyplot as plt
import matplotlib.font_manager as fm
from FinMind.data import DataLoader
from sqlalchemy import create_engine, text
from datetime import datetime
import urllib.parse

# --- 字型：Linux (Noto CJK) / Windows (Microsoft JhengHei) ---
_FONT_PATHS = [
    '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',
    '/usr/share/fonts/opentype/noto/NotoSansCJKtc-Regular.otf',
    '/usr/share/fonts/truetype/noto/NotoSansCJKtc-Regular.otf',
]
for _fp in _FONT_PATHS:
    if os.path.exists(_fp):
        fm.fontManager.addfont(_fp)
        break

matplotlib.rcParams['font.sans-serif'] = [
    'Noto Sans CJK TC', 'Noto Sans CJK SC',
    'Microsoft JhengHei', 'PingFang TC', 'sans-serif',
]
matplotlib.rcParams['axes.unicode_minus'] = False

# --- 設定（優先讀環境變數，開發預設值已填入）---
FINMIND_TOKEN = os.environ.get("FINMIND_TOKEN", "")

_DB_SERVER = os.environ.get("DB_SERVER",   "43.153.159.36,30147")
_DB_NAME   = os.environ.get("DB_NAME",     "gemio")
_DB_USER   = os.environ.get("DB_USER",     "sa")
_DB_PWD    = os.environ.get("DB_PASSWORD", "7TH5AIxg3N9jBcXsdJqZ4o6V82t10mpv")
_DB_DRIVER = "ODBC Driver 18 for SQL Server"

STOCKS         = {"2330": "台積電", "2382": "廣達"}
START_DATE     = "2023-01-01"
ROLLING_WINDOW = 60


# ------------------------------------------------------------------ helpers --

def get_engine():
    params = urllib.parse.quote_plus(
        f"DRIVER={{{_DB_DRIVER}}};"
        f"SERVER={_DB_SERVER};"
        f"DATABASE={_DB_NAME};"
        f"UID={_DB_USER};"
        f"PWD={_DB_PWD};"
        f"TrustServerCertificate=yes;"
    )
    return create_engine(f"mssql+pyodbc:///?odbc_connect={params}")


def create_tables(engine):
    with engine.begin() as conn:
        conn.execute(text("""
            IF NOT EXISTS (
                SELECT * FROM INFORMATION_SCHEMA.TABLES
                WHERE TABLE_NAME = 'stock_price'
            )
            CREATE TABLE stock_price (
                stock_id    NVARCHAR(10) NOT NULL,
                trade_date  DATE         NOT NULL,
                open_price  FLOAT,
                high_price  FLOAT,
                low_price   FLOAT,
                close_price FLOAT,
                volume      BIGINT,
                CONSTRAINT PK_stock_price PRIMARY KEY (stock_id, trade_date)
            )
        """))
        conn.execute(text("""
            IF NOT EXISTS (
                SELECT * FROM INFORMATION_SCHEMA.TABLES
                WHERE TABLE_NAME = 'correlation_analysis'
            )
            CREATE TABLE correlation_analysis (
                trade_date       DATE NOT NULL PRIMARY KEY,
                rolling_corr_60d FLOAT,
                tsmc_return      FLOAT,
                quanta_return    FLOAT
            )
        """))


def fetch_stock_data(stock_id: str) -> pd.DataFrame:
    end_date = datetime.now().strftime("%Y-%m-%d")
    dl = DataLoader()
    if FINMIND_TOKEN:
        dl.login_by_token(api_token=FINMIND_TOKEN)
    df = dl.taiwan_stock_daily(
        stock_id=stock_id,
        start_date=START_DATE,
        end_date=end_date,
    )
    df = df.rename(columns={
        "date":           "trade_date",
        "open":           "open_price",
        "max":            "high_price",
        "min":            "low_price",
        "close":          "close_price",
        "Trading_Volume": "volume",
    })
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    return df[["stock_id", "trade_date", "open_price", "high_price",
               "low_price", "close_price", "volume"]]


def upsert_stock_price(engine, df: pd.DataFrame):
    with engine.begin() as conn:
        df.to_sql("stock_price_staging", conn, if_exists="replace", index=False)
        conn.execute(text("""
            MERGE stock_price AS target
            USING stock_price_staging AS source
            ON  target.stock_id   = source.stock_id
            AND target.trade_date = source.trade_date
            WHEN MATCHED THEN UPDATE SET
                open_price  = source.open_price,
                high_price  = source.high_price,
                low_price   = source.low_price,
                close_price = source.close_price,
                volume      = source.volume
            WHEN NOT MATCHED THEN INSERT
                (stock_id, trade_date, open_price, high_price,
                 low_price, close_price, volume)
            VALUES
                (source.stock_id, source.trade_date, source.open_price,
                 source.high_price, source.low_price,
                 source.close_price, source.volume);
        """))
        conn.execute(text("DROP TABLE stock_price_staging"))


def analyze_correlation(engine) -> tuple[pd.DataFrame, float]:
    df = pd.read_sql("""
        SELECT stock_id, trade_date, close_price
        FROM   stock_price
        WHERE  stock_id IN ('2330', '2382')
        ORDER  BY trade_date
    """, engine)
    df["trade_date"] = pd.to_datetime(df["trade_date"])

    pivot = df.pivot(index="trade_date", columns="stock_id",
                     values="close_price").dropna()
    returns = pivot.pct_change().dropna()
    returns.columns = ["tsmc_return", "quanta_return"]

    overall_corr = returns["tsmc_return"].corr(returns["quanta_return"])
    returns["rolling_corr_60d"] = (
        returns["tsmc_return"]
        .rolling(window=ROLLING_WINDOW)
        .corr(returns["quanta_return"])
    )
    return returns, overall_corr


def save_analysis(engine, df: pd.DataFrame):
    out = (df.reset_index()
             [["trade_date", "rolling_corr_60d", "tsmc_return", "quanta_return"]]
             .dropna(subset=["rolling_corr_60d"]))
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE TABLE correlation_analysis"))
        out.to_sql("correlation_analysis", conn, if_exists="append", index=False)


def plot_results_to_base64(df: pd.DataFrame, overall_corr: float) -> str:
    fig, axes = plt.subplots(1, 2, figsize=(15, 5))

    axes[0].scatter(df["tsmc_return"], df["quanta_return"],
                    alpha=0.4, s=15, color="steelblue")
    axes[0].axhline(0, color="gray", linewidth=0.5)
    axes[0].axvline(0, color="gray", linewidth=0.5)
    axes[0].set_xlabel("台積電 日報酬率")
    axes[0].set_ylabel("廣達 日報酬率")
    axes[0].set_title(f"日報酬率散點圖（Pearson r = {overall_corr:.3f}）")
    axes[0].grid(alpha=0.3)

    axes[1].plot(df.index, df["rolling_corr_60d"],
                 color="darkorange", linewidth=1.2)
    axes[1].axhline(overall_corr, color="red", linestyle="--",
                    label=f"全期平均 {overall_corr:.3f}")
    axes[1].set_xlabel("日期")
    axes[1].set_ylabel("相關係數")
    axes[1].set_title(f"{ROLLING_WINDOW} 日滾動相關係數")
    axes[1].legend()
    axes[1].grid(alpha=0.3)

    plt.tight_layout()
    buf = io.BytesIO()
    plt.savefig(buf, format='png', dpi=120, bbox_inches="tight")
    plt.close(fig)
    buf.seek(0)
    return base64.b64encode(buf.read()).decode('utf-8')


# ------------------------------------------------------------------- public --

def run_full_analysis() -> tuple[pd.DataFrame, float, str]:
    """抓資料 → 存 DB → 計算相關性 → 回傳 (DataFrame, 相關係數, 圖表base64)"""
    engine = get_engine()
    create_tables(engine)

    for stock_id, name in STOCKS.items():
        print(f"抓取 {name}({stock_id})...")
        df = fetch_stock_data(stock_id)
        upsert_stock_price(engine, df)
        print(f"  寫入 {len(df)} 筆")

    print("計算相關性...")
    analysis_df, overall_corr = analyze_correlation(engine)
    print(f"  Pearson r = {overall_corr:.4f}")

    save_analysis(engine, analysis_df)
    print("  分析結果已寫入 correlation_analysis")

    chart_b64 = plot_results_to_base64(analysis_df, overall_corr)
    return analysis_df, overall_corr, chart_b64


def main():
    analysis_df, overall_corr, chart_b64 = run_full_analysis()
    with open("correlation_analysis.png", "wb") as f:
        f.write(base64.b64decode(chart_b64))
    print("圖表已儲存為 correlation_analysis.png")


if __name__ == "__main__":
    main()
