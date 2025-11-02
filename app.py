from flask import Flask, render_template, request, redirect, url_for
from markupsafe import Markup
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import mysql.connector
import datetime
import warnings

warnings.filterwarnings("ignore", category=UserWarning, module="pandas")

app = Flask(__name__)

# -----------------------------
#  DATABASE CONFIG
# -----------------------------
DB_CONFIG = {
    "host": "localhost",
    "user": "root",
    "password": "sakila",  # kendi şifreni yaz
    "database": "xxxreports"  # kendi veritabanını yaz
}

PASTEL = [
    "#000002",  # siyah
    "#C8E3D4",  # açık yeşil
    "#BDE0FE",  # açık gökyüzü mavisi
    "#D3E4CD",  # nane yeşili
]

# -----------------------------
#  DATABASE FUNCTIONS
# -----------------------------
def get_connection():
    return mysql.connector.connect(**DB_CONFIG)


def get_all_reports():
    conn = get_connection()
    try:
        df = pd.read_sql("SELECT * FROM reports ORDER BY category, id", conn)
    finally:
        conn.close()
    return df.to_dict(orient="records")


def get_report(report_id):
    conn = get_connection()
    try:
        df = pd.read_sql("SELECT * FROM reports WHERE id = %s", conn, params=(report_id,))
    finally:
        conn.close()
    if df.empty:
        return None
    return df.iloc[0].to_dict()


# -----------------------------
#  ROUTES
# -----------------------------
@app.route("/")
def index():
    reports = get_all_reports()
    categories = sorted(set(r["category"] for r in reports))
    return render_template(
        "index.html",
        reports=reports,
        categories=categories,
        chart=None,
        table=None,
        query="",
        current_report=None,
        current_category=""
    )


@app.route("/admin")
def admin():
    reports = get_all_reports()
    categories = sorted(set(r["category"] for r in reports))
    return render_template("admin.html", reports=reports, categories=categories)


@app.route("/report/<int:report_id>", methods=["GET", "POST"])
def show_report(report_id):
    report = get_report(report_id)
    if report is None:
        return "Rapor bulunamadı", 404

    query = report.get("query", "")
    chart_html = None
    table_html = None

    # Güncelleme işlemi (rapor adını veya sorgusunu değiştirme)
    if request.method == "POST":
        new_name = request.form.get("new_name", report["name"])
        new_query = request.form.get("query", query)

        conn = get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute(
                "UPDATE reports SET name=%s, query=%s WHERE id=%s",
                (new_name, new_query, report_id)
            )
            conn.commit()
        finally:
            conn.close()

        report["name"] = new_name
        report["query"] = new_query
        query = new_query

    # -----------------------------
    #  PARAMETRELER
    # -----------------------------
    start_date = request.args.get(
        "start_date", (datetime.date.today() - datetime.timedelta(days=1)).strftime("%Y-%m-%d")
    )
    end_date = request.args.get("end_date", datetime.date.today().strftime("%Y-%m-%d"))
    date = request.args.get("date", datetime.date.today().strftime("%Y-%m-%d"))
    kurum_kodu = request.args.get("kurum_kodu", "")

    # Placeholder tespiti
    has_range = ("{{start_date}}" in query) and ("{{end_date}}" in query)
    has_single = ("{{date}}" in query) and not has_range
    has_kurum = "{{kurum_kodu}}" in query

    # Kurum listesi
    kurumlar = []
    if has_kurum:
        conn = get_connection()
        try:
            kurumlar = pd.read_sql(
                "SELECT kurum_kodu, kurum_adi FROM kurumlar ORDER BY kurum_adi", conn
            ).to_dict(orient="records")
        finally:
            conn.close()

    # -----------------------------
    #  QUERY ÇALIŞTIRMA
    # -----------------------------
    query_runtime = (
        query.replace("{{start_date}}", f"'{start_date}'")
        .replace("{{end_date}}", f"'{end_date}'")
        .replace("{{date}}", f"'{date}'")
    )

    if has_kurum and kurum_kodu:
        query_runtime = query_runtime.replace("{{kurum_kodu}}", f"'{kurum_kodu}'")
    elif has_kurum:
        query_runtime = query_runtime.replace("{{kurum_kodu}}", "''")

    try:
        conn = get_connection()
        try:
            df = pd.read_sql(query_runtime, conn)
        finally:
            conn.close()

        if not df.empty:
            # Sayısal kolonları tanı
            for col in df.columns:
                df[col] = pd.to_numeric(df[col], errors="ignore")

            cols = df.columns.tolist()
            x_col = cols[0]
            y_cols = cols[1:]

            fig = make_subplots(specs=[[{"secondary_y": True}]])
            y_medians = {}

            for col in y_cols:
                numeric_values = pd.to_numeric(df[col], errors="coerce").dropna()
                y_medians[col] = numeric_values.median() if not numeric_values.empty else 0

            min_val = min(v for v in y_medians.values() if v is not None)
            threshold = 100

            # 🔹 X ekseni line, Y ekseni bar olarak gösterim
            for col in y_cols:
                use_secondary = y_medians[col] > (min_val * threshold)
                if use_secondary:
                    # Sağ eksen (büyük değerler): line
                    fig.add_trace(
                        go.Scatter(
                            x=df[x_col],
                            y=df[col],
                            mode="lines+markers",
                            name=col
                        ),
                        secondary_y=True
                    )
                else:
                    # Sol eksen (küçük değerler): bar
                    fig.add_trace(
                        go.Bar(
                            x=df[x_col],
                            y=df[col],
                            name=col
                        ),
                        secondary_y=False
                    )

            # Barlar yan yana
            fig.update_layout(barmode="group")

            fig.update_layout(
                title=report["name"],
                colorway=PASTEL,
                width=1200,
                height=500,
                template="plotly_white",
                title_x=0.5,
                legend=dict(orientation="h", yanchor="bottom", y=-0.3, xanchor="center", x=0.5)
            )

            # Tarih/saat ekseni formatı
            if pd.api.types.is_datetime64_any_dtype(df[x_col]):
                fig.update_xaxes(
                    tickangle=300,
                    tickformat="%d-%b-%Y %H:%M",
                    tickmode="auto",
                    ticklabelmode="period"
                )
            else:
                fig.update_xaxes(
                    tickangle=300,
                    tickformat="%d-%b-%Y",
                    tickmode="linear",
                    dtick=86400000.0,
                    ticklabelmode="period"
                )

            fig.update_yaxes(title_text="Sol Eksen (Bar - küçük değerler)", secondary_y=False)
            fig.update_yaxes(title_text="Sağ Eksen (Line - büyük değerler)", secondary_y=True)

            chart_html = Markup(fig.to_html(full_html=False))
            table_html = Markup(
                df.to_html(classes="result-table", index=False, border=0, justify="center")
            )
        else:
            chart_html = "<p style='color:orange;'>Sorgu sonuç döndürmedi.</p>"
            table_html = "<p style='color:orange;'>Tablo gösterilecek veri bulunamadı.</p>"

    except Exception as e:
        chart_html = f"<p style='color:red;'>Sorgu çalıştırılırken hata: {e}</p>"
        table_html = "<p style='color:red;'>Tablo oluşturulamadı.</p>"

    # -----------------------------
    #  TEMPLATE RENDER
    # -----------------------------
    reports = get_all_reports()
    categories = sorted(set(r["category"] for r in reports))

    return render_template(
        "index.html",
        reports=reports,
        categories=categories,
        chart=chart_html,
        table=table_html,
        query=query,
        current_report=report,
        current_category=report.get("category", ""),
        start_date=start_date,
        end_date=end_date,
        date=date,
        has_range=has_range,
        has_single=has_single,
        has_kurum=has_kurum,
        kurumlar=kurumlar,
        kurum_kodu=kurum_kodu
    )


# -----------------------------
#  RAPOR EKLE / SİL
# -----------------------------
@app.route("/add_report", methods=["POST"])
def add_report():
    category = request.form.get("category")
    name = request.form.get("name")
    query = request.form.get("query", "SELECT 1 AS x, 1 AS y")

    if not category or not name:
        return "Eksik bilgi gönderildi.", 400

    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "INSERT INTO reports (category, name, query) VALUES (%s, %s, %s)",
            (category, name, query)
        )
        conn.commit()
    finally:
        conn.close()

    return redirect(url_for("index"))


@app.route("/delete_report/<int:report_id>", methods=["POST"])
def delete_report(report_id):
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM reports WHERE id=%s", (report_id,))
        conn.commit()
    finally:
        conn.close()
    return redirect(url_for("index"))


# -----------------------------
#  MAIN
# -----------------------------
if __name__ == "__main__":
    app.run(debug=True)
