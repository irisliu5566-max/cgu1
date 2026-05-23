import os
import traceback
from flask import Flask, render_template_string, request

app = Flask(__name__)

_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-TW">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>台積電 vs 廣達 關聯性分析</title>
<style>
  *{box-sizing:border-box}
  body{font-family:'Microsoft JhengHei','Noto Sans CJK TC',sans-serif;
       max-width:1200px;margin:0 auto;padding:24px;background:#f5f7fa;color:#333}
  h1{margin-bottom:4px}
  .sub{color:#888;font-size:14px;margin-bottom:20px}
  .btn{background:#0070f3;color:#fff;border:none;padding:12px 28px;
       border-radius:6px;cursor:pointer;font-size:15px}
  .btn:hover{background:#005fd3}
  .btn:active{transform:scale(.98)}
  .stats{display:flex;gap:14px;flex-wrap:wrap;margin:22px 0}
  .card{background:#fff;border:1px solid #e0e0e0;border-radius:8px;
        padding:14px 20px;min-width:170px}
  .card-label{font-size:12px;color:#888;margin-bottom:6px}
  .card-val{font-size:26px;font-weight:700;color:#0070f3}
  .chart{margin-top:16px}
  .chart img{max-width:100%;border-radius:8px;box-shadow:0 2px 12px rgba(0,0,0,.1)}
  .ok {background:#e6f4ea;color:#0a7a0a;padding:10px 16px;border-radius:6px;margin:12px 0}
  .err{background:#fdecea;color:#c00;    padding:10px 16px;border-radius:6px;margin:12px 0}
  .hint{color:#aaa;font-size:14px;margin-top:20px}
  .spinner{display:none;margin-left:10px;vertical-align:middle}
</style>
</head>
<body>
<h1>台積電(2330) vs 廣達(2382) 股價關聯性分析</h1>
<p class="sub">資料來源：FinMind｜資料庫：SQL Server (gemio)</p>

{% if msg_ok  %}<div class="ok" >{{ msg_ok  }}</div>{% endif %}
{% if msg_err %}<div class="err">錯誤：{{ msg_err }}</div>{% endif %}

<form method="post" action="/run"
      onsubmit="this.querySelector('.btn').disabled=true;
                this.querySelector('.btn').textContent='分析中…'">
  <button class="btn" type="submit">執行分析</button>
</form>

{% if corr is not none %}
<div class="stats">
  <div class="card">
    <div class="card-label">全期 Pearson 相關係數</div>
    <div class="card-val">{{ "%.4f"|format(corr) }}</div>
  </div>
  <div class="card">
    <div class="card-label">最新 60日滾動相關係數</div>
    <div class="card-val">{{ "%.4f"|format(latest_rolling) }}</div>
  </div>
  <div class="card">
    <div class="card-label">最後更新日期</div>
    <div class="card-val" style="font-size:16px;padding-top:6px">{{ last_date }}</div>
  </div>
</div>
{% endif %}

{% if chart_b64 %}
<div class="chart">
  <img src="data:image/png;base64,{{ chart_b64 }}" alt="關聯性分析圖表">
</div>
{% else %}
<p class="hint">尚無資料，請點擊「執行分析」按鈕開始（首次約需 30 秒）。</p>
{% endif %}

</body>
</html>"""


def _load_from_db():
    """Try to read the latest analysis from DB. Returns dict or None."""
    try:
        from stock_correlation import get_engine, analyze_correlation, plot_results_to_base64
        engine  = get_engine()
        df, corr = analyze_correlation(engine)
        valid    = df.dropna(subset=["rolling_corr_60d"])
        if valid.empty:
            return None
        return dict(
            corr           = float(corr),
            latest_rolling = float(valid["rolling_corr_60d"].iloc[-1]),
            last_date      = str(valid.index[-1].date()),
            chart_b64      = plot_results_to_base64(df, corr),
        )
    except Exception:
        return None


@app.route('/')
def index():
    data = _load_from_db() or {}
    return render_template_string(
        _TEMPLATE,
        corr           = data.get('corr'),
        latest_rolling = data.get('latest_rolling'),
        last_date      = data.get('last_date'),
        chart_b64      = data.get('chart_b64'),
        msg_ok         = None,
        msg_err        = None,
    )


@app.route('/run', methods=['POST'])
def run():
    try:
        from stock_correlation import run_full_analysis
        analysis_df, overall_corr, chart_b64 = run_full_analysis()

        valid = analysis_df.dropna(subset=["rolling_corr_60d"])
        return render_template_string(
            _TEMPLATE,
            corr           = float(overall_corr),
            latest_rolling = float(valid["rolling_corr_60d"].iloc[-1]),
            last_date      = str(valid.index[-1].date()),
            chart_b64      = chart_b64,
            msg_ok         = f"分析完成！全期 Pearson r = {overall_corr:.4f}",
            msg_err        = None,
        )
    except Exception as e:
        print(traceback.format_exc())
        return render_template_string(
            _TEMPLATE,
            corr=None, latest_rolling=None,
            last_date=None, chart_b64=None,
            msg_ok=None, msg_err=str(e),
        ), 500


if __name__ == '__main__':
    port = int(os.environ.get('PORT', 8080))
    app.run(host='0.0.0.0', port=port, debug=False)
