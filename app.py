import os
from flask import Flask, jsonify, render_template, request
from services.pagerank import crawl_website, is_valid_url
from services.paper import crawl_papers_and_analyze

app = Flask(__name__)


@app.route("/")
def home():
    return render_template("home.html")


@app.route("/pagerank")
def pagerank():
    return render_template("pagerank.html")


@app.route("/paper")
def paper():
    return render_template("paper.html")


@app.route("/api/crawl", methods=["POST"])
def api_crawl():
    data = request.json or {}
    url = data.get("url", "").strip()
    depth = int(data.get("depth", 1))
    max_pages = int(data.get("max_pages", 50))

    if not url.startswith(("http://", "https://")):
        url = "https://" + url

    if not is_valid_url(url):
        return jsonify({"error": "URL tidak valid"}), 400

    result = crawl_website(url, max_depth=depth, max_pages=max_pages)
    return jsonify(result)


@app.route("/api/paper-crawl", methods=["POST"])
def api_paper_crawl():
    data = request.json or {}
    query = (data.get("query") or "").strip()
    if not query:
        return jsonify({"error": "Kueri pencarian tidak boleh kosong"}), 400

    try:
        max_papers = int(data.get("max_papers", 10))
    except (TypeError, ValueError):
        max_papers = 10

    try:
        year_start = int(data.get("year_start", 2022))
    except (TypeError, ValueError):
        year_start = 2022

    try:
        year_end = int(data.get("year_end", 2026))
    except (TypeError, ValueError):
        year_end = 2026

    try:
        result = crawl_papers_and_analyze(
            query=query,
            max_papers=max_papers,
            year_start=year_start,
            year_end=year_end,
        )
        return jsonify(result)
    except Exception as exc:
        print(f"Error saat paper crawling: {exc}")
        return jsonify({"error": f"Gagal memproses paper crawling: {exc}"}), 500


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)