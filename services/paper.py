from collections import Counter, defaultdict
from itertools import combinations
import networkx as nx
import requests

OPENALEX_WORKS_URL = "https://api.openalex.org/works"
HEADERS = {
    "User-Agent": "mailto:student-crawler@example.com"
}


def normalize_doi(doi_or_url):
    if not doi_or_url:
        return ""
    doi = str(doi_or_url).strip().lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "https://dx.doi.org/", "http://dx.doi.org/", "doi:"):
        if doi.startswith(prefix):
            doi = doi[len(prefix):]
    return doi.strip()


def normalize_openalex_id(openalex_url_or_id):
    if not openalex_url_or_id:
        return ""
    val = str(openalex_url_or_id).strip()
    if "/" in val:
        val = val.rstrip("/").split("/")[-1]
    return val.upper()


def _reconstruct_abstract(inverted_index):
    if not inverted_index or not isinstance(inverted_index, dict):
        return ""
    words = []
    for word, positions in inverted_index.items():
        if isinstance(positions, list):
            for pos in positions:
                words.append((pos, word))
    words.sort(key=lambda x: x[0])
    return " ".join(w for _, w in words)


def _fetch_work_by_id(work_id, cache):
    work_id = normalize_openalex_id(work_id)
    if not work_id:
        return None
    if work_id in cache:
        return cache[work_id]

    try:
        resp = requests.get(
            f"{OPENALEX_WORKS_URL}/{work_id}",
            params={
                "select": "id,doi,title,publication_year,authorships,primary_location,cited_by_count"
            },
            headers=HEADERS,
            timeout=8,
        )
        if resp.status_code == 200:
            data = resp.json()
            cache[work_id] = data
            return data
    except Exception as exc:
        print(f"Gagal mengambil detail referensi {work_id}: {exc}")

    cache[work_id] = None
    return None


def _extract_source_name(work_obj):
    if not work_obj:
        return ""
    loc = work_obj.get("primary_location") or {}
    source = loc.get("source") or {}
    return source.get("display_name") or ""


def _extract_authors(work_obj, limit=4):
    if not work_obj:
        return []
    authors = []
    for auth in (work_obj.get("authorships") or [])[:limit]:
        name = ((auth.get("author") or {}).get("display_name") or "").strip()
        if name:
            authors.append(name)
    return authors


def crawl_papers_and_analyze(
    query,
    max_papers=10,
    year_start=2022,
    year_end=2026,
    max_refs_per_paper=40,
    enrich_ref_metadata=True,
):
    query = (query or "").strip()
    max_papers = max(1, min(int(max_papers or 10), 30))
    year_start = int(year_start) if year_start else 2022
    year_end = int(year_end) if year_end else 2026
    if year_start > year_end:
        year_start, year_end = year_end, year_start

    filters = []
    if year_start and year_end:
        filters.append(f"from_publication_date:{year_start}-01-01,to_publication_date:{year_end}-12-31")

    params = {
        "search": query,
        "per-page": max_papers,
        "sort": "cited_by_count:desc",
        "select": "id,doi,title,publication_year,authorships,primary_location,referenced_works,cited_by_count,abstract_inverted_index",
    }
    if filters:
        params["filter"] = ",".join(filters)

    resp = requests.get(OPENALEX_WORKS_URL, params=params, headers=HEADERS, timeout=15)
    resp.raise_for_status()
    raw_works = (resp.json() or {}).get("results") or []

    seed_records = []
    seed_id_set = set()
    ref_to_seeds = defaultdict(list)       # ref_key -> list of seed_key
    seed_to_refs = defaultdict(list)       # seed_key -> list of ref_key
    ref_raw_ids = {}                     # ref_key -> openalex_id
    ref_meta_store = {}                  # ref_key -> dict metadata

    total_raw_edges = 0
    no_ref_count = 0

    for idx, work in enumerate(raw_works[:max_papers], start=1):
        oa_id = normalize_openalex_id(work.get("id"))
        doi = normalize_doi(work.get("doi"))
        seed_key = doi if doi else (oa_id or f"seed_{idx}")
        seed_id_set.add(seed_key)

        title = (work.get("title") or "Judul tidak tersedia").strip()
        year = work.get("publication_year") or "-"
        authors = _extract_authors(work)
        venue = _extract_source_name(work)
        abstract = _reconstruct_abstract(work.get("abstract_inverted_index"))

        ref_urls = work.get("referenced_works") or []
        limited_refs = ref_urls[:max_refs_per_paper]

        if len(ref_urls) == 0:
            no_ref_count += 1

        extracted_ref_keys = []
        seen_in_this_seed = set()

        for r_url in limited_refs:
            r_oa_id = normalize_openalex_id(r_url)
            if not r_oa_id:
                continue
            ref_key = r_oa_id
            ref_raw_ids[ref_key] = r_oa_id

            if ref_key not in seen_in_this_seed:
                seen_in_this_seed.add(ref_key)
                extracted_ref_keys.append(ref_key)
                ref_to_seeds[ref_key].append(seed_key)
                seed_to_refs[seed_key].append(ref_key)
                total_raw_edges += 1

            if ref_key not in ref_meta_store:
                ref_meta_store[ref_key] = {
                    "id": ref_key,
                    "openalex_id": r_oa_id,
                    "doi": "",
                    "title": r_oa_id,
                    "year": "-",
                    "authors": [],
                    "venue": "",
                    "cited_by_seed_count": 0,
                    "cited_by_seeds": [],
                }

        seed_records.append({
            "rank": idx,
            "key": seed_key,
            "openalex_id": oa_id,
            "doi": doi,
            "doi_url": f"https://doi.org/{doi}" if doi else "",
            "title": title,
            "year": year,
            "authors": authors,
            "venue": venue,
            "ref_count": len(extracted_ref_keys),
            "raw_ref_count": len(ref_urls),
            "has_references": len(ref_urls) > 0,
            "references": extracted_ref_keys,
            "abstract_snippet": abstract[:220] + ("..." if len(abstract) > 220 else ""),
        })

    # Ambil metadata detail referensi yang paling sering dikutip agar tetap ringan
    ref_cache = {}
    if enrich_ref_metadata and ref_to_seeds:
        top_refs_for_meta = sorted(
            ref_to_seeds.keys(),
            key=lambda k: len(ref_to_seeds[k]),
            reverse=True,
        )[:80]
        for r_key in top_refs_for_meta:
            detail = _fetch_work_by_id(ref_raw_ids.get(r_key, r_key), ref_cache)
            if detail:
                r_doi = normalize_doi(detail.get("doi"))
                ref_meta_store[r_key].update({
                    "doi": r_doi,
                    "doi_url": f"https://doi.org/{r_doi}" if r_doi else "",
                    "title": (detail.get("title") or r_key).strip(),
                    "year": detail.get("publication_year") or "-",
                    "authors": _extract_authors(detail),
                    "venue": _extract_source_name(detail),
                })

    seed_lookup = {s["key"]: s for s in seed_records}

    for r_key, citing_seeds in ref_to_seeds.items():
        meta = ref_meta_store[r_key]
        meta["cited_by_seed_count"] = len(citing_seeds)
        meta["cited_by_seeds"] = [
            {
                "key": sk,
                "title": seed_lookup[sk]["title"] if sk in seed_lookup else sk,
                "doi": seed_lookup[sk]["doi"] if sk in seed_lookup else "",
            }
            for sk in citing_seeds
        ]

    # Membangun graf sitasi (depth 1: seed -> referensi)
    G = nx.DiGraph()
    for s in seed_records:
        G.add_node(
            s["key"],
            node_type="seed",
            label=s["title"],
            doi=s["doi"],
            year=s["year"],
            authors=s["authors"],
            venue=s["venue"],
            cited_by_count=0,
            cited_by_titles=[],
        )

    for r_key, meta in ref_meta_store.items():
        citing_titles = [
            seed_lookup[sk]["title"] for sk in ref_to_seeds.get(r_key, []) if sk in seed_lookup
        ]
        if r_key not in G:
            G.add_node(
                r_key,
                node_type="reference",
                label=meta["title"],
                doi=meta["doi"],
                year=meta["year"],
                authors=meta["authors"],
                venue=meta["venue"],
                cited_by_count=len(ref_to_seeds.get(r_key, [])),
                cited_by_titles=citing_titles,
            )
        else:
            G.nodes[r_key]["cited_by_count"] = len(ref_to_seeds.get(r_key, []))
            G.nodes[r_key]["cited_by_titles"] = citing_titles

    for s in seed_records:
        for r_key in s["references"]:
            if s["key"] != r_key:
                G.add_edge(s["key"], r_key)

    # Analisis Ko-sitasi (dua referensi dikutip oleh seed yang sama)
    cocitation_pair_counts = Counter()
    total_cocitation_by_ref = Counter()

    for s in seed_records:
        refs = sorted(set(s["references"]))
        if len(refs) >= 2:
            for r1, r2 in combinations(refs, 2):
                pair = (r1, r2)
                cocitation_pair_counts[pair] += 1
                total_cocitation_by_ref[r1] += 1
                total_cocitation_by_ref[r2] += 1

    cocitation_pairs = []
    for (r1, r2), weight in cocitation_pair_counts.most_common(100):
        m1 = ref_meta_store.get(r1, {})
        m2 = ref_meta_store.get(r2, {})
        cocitation_pairs.append({
            "source_id": r1,
            "source_title": m1.get("title", r1),
            "source_doi": m1.get("doi", ""),
            "target_id": r2,
            "target_title": m2.get("title", r2),
            "target_doi": m2.get("doi", ""),
            "cocitation_count": weight,
        })

    top_cocited_papers = []
    for r_key, total_score in total_cocitation_by_ref.most_common(50):
        meta = ref_meta_store.get(r_key, {})
        top_cocited_papers.append({
            "id": r_key,
            "title": meta.get("title", r_key),
            "doi": meta.get("doi", ""),
            "year": meta.get("year", "-"),
            "venue": meta.get("venue", ""),
            "cited_by_seed_count": meta.get("cited_by_seed_count", 0),
            "total_cocitation_score": total_score,
        })

    # Analisis Kopling Bibliografi (pasangan seed dengan referensi bersama terbanyak)
    coupling_pairs = []
    seed_keys_ordered = [s["key"] for s in seed_records]
    for k1, k2 in combinations(seed_keys_ordered, 2):
        refs1 = set(seed_to_refs.get(k1, []))
        refs2 = set(seed_to_refs.get(k2, []))
        shared = sorted(refs1.intersection(refs2))
        if shared:
            s1 = seed_lookup[k1]
            s2 = seed_lookup[k2]
            coupling_pairs.append({
                "paper1_key": k1,
                "paper1_title": s1["title"],
                "paper1_doi": s1["doi"],
                "paper2_key": k2,
                "paper2_title": s2["title"],
                "paper2_doi": s2["doi"],
                "shared_count": len(shared),
                "shared_references": [
                    {
                        "id": rk,
                        "title": ref_meta_store.get(rk, {}).get("title", rk),
                        "doi": ref_meta_store.get(rk, {}).get("doi", ""),
                    }
                    for rk in shared
                ],
            })

    coupling_pairs.sort(key=lambda x: x["shared_count"], reverse=True)

    # Analisis Tautan: PageRank & In-Degree
    pr_scores = nx.pagerank(G, alpha=0.85) if len(G.nodes) > 0 else {}
    link_analysis = []
    for node_id, attrs in G.nodes(data=True):
        link_analysis.append({
            "id": node_id,
            "title": attrs.get("label", node_id),
            "doi": attrs.get("doi", ""),
            "year": attrs.get("year", "-"),
            "node_type": attrs.get("node_type", "reference"),
            "pagerank": round(pr_scores.get(node_id, 0.0), 6),
            "in_degree": G.in_degree(node_id),
            "out_degree": G.out_degree(node_id),
        })

    link_analysis.sort(key=lambda x: (x["pagerank"], x["in_degree"]), reverse=True)

    # Format nodes & edges untuk vis-network di frontend
    graph_nodes = []
    for item in link_analysis:
        graph_nodes.append({
            "id": item["id"],
            "label": item["title"],
            "doi": item["doi"],
            "year": item["year"],
            "authors": G.nodes[item["id"]].get("authors", []),
            "venue": G.nodes[item["id"]].get("venue", ""),
            "node_type": item["node_type"],
            "cited_by_count": item["in_degree"],
            "pagerank": item["pagerank"],
            "cited_by_titles": G.nodes[item["id"]].get("cited_by_titles", []),
        })

    graph_edges = [{"from": u, "to": v} for u, v in G.edges()]

    summary = {
        "seed_count": len(seed_records),
        "total_references": total_raw_edges,
        "unique_references": len(ref_meta_store),
        "graph_edges": G.number_of_edges(),
        "without_references": no_ref_count,
    }

    return {
        "query": query,
        "year_start": year_start,
        "year_end": year_end,
        "summary": summary,
        "papers": seed_records,
        "graph": {
            "nodes": graph_nodes,
            "edges": graph_edges,
        },
        "cocitation": {
            "pairs": cocitation_pairs,
            "top_papers": top_cocited_papers,
        },
        "bibliographic_coupling": coupling_pairs,
        "link_analysis": link_analysis,
    }