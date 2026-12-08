import os
from flask import Flask, jsonify, render_template, request
from services.pagerank import crawl_website, is_valid_url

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


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)