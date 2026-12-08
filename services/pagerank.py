from collections import deque
from urllib.parse import urljoin, urlparse
import networkx as nx
import requests
from bs4 import BeautifulSoup


def is_valid_url(url):
    parsed = urlparse(url)
    return bool(parsed.netloc) and bool(parsed.scheme) and parsed.scheme in ["http", "https"]


def clean_url(url):
    parsed = urlparse(url)
    cleaned = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
    return cleaned.rstrip("/")


def crawl_website(start_url, max_depth=2, max_pages=60):
    start_url = clean_url(start_url)
    visited = set()
    queue = deque([(start_url, 0)])
    edges = []
    nodes_set = {start_url}

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    }

    while queue and len(visited) < max_pages:
        current_url, depth = queue.popleft()

        if current_url in visited or depth > max_depth:
            continue

        visited.add(current_url)

        try:
            response = requests.get(current_url, headers=headers, timeout=5)
            if "text/html" not in response.headers.get("Content-Type", ""):
                continue

            soup = BeautifulSoup(response.text, "html.parser")

            for a_tag in soup.find_all("a", href=True):
                raw_link = a_tag["href"]
                full_url = clean_url(urljoin(current_url, raw_link))

                if is_valid_url(full_url) and full_url != current_url:
                    edges.append((current_url, full_url))
                    nodes_set.add(full_url)

                    if depth + 1 <= max_depth and full_url not in visited:
                        queue.append((full_url, depth + 1))

        except Exception as e:
            print(f"Gagal mengakses {current_url}: {e}")
            continue

    G = nx.DiGraph()
    G.add_nodes_from(nodes_set)
    G.add_edges_from(edges)

    pagerank_scores = nx.pagerank(G, alpha=0.85) if len(G.nodes) > 0 else {}

    nodes_data = []
    for node in G.nodes():
        score = pagerank_scores.get(node, 0)
        nodes_data.append({
            "id": node,
            "label": node.replace("https://", "").replace("http://", ""),
            "pagerank": round(score, 6),
            "in_degree": G.in_degree(node),
            "out_degree": G.out_degree(node),
        })

    nodes_data.sort(key=lambda x: x["pagerank"], reverse=True)
    edges_data = [{"from": u, "to": v} for u, v in G.edges()]

    return {
        "nodes": nodes_data,
        "edges": edges_data,
        "total_nodes": len(nodes_data),
        "total_edges": len(edges_data),
    }