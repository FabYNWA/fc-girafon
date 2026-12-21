"""
FC Girafon — générateur de site statique.
Lit les CSV exportés de Grist (plus tard : l'API Grist directement) et
produit les pages HTML dans output/.
"""
import re
import unicodedata
import hashlib
from datetime import datetime, date
import pandas as pd
from pathlib import Path

DATA = Path(__file__).parent / "data"
OUT = Path(__file__).parent / "output"

CLUB = "FC GIRAFON"
SEASON = None  # saison en cours de génération (change à chaque passage de la boucle dans main())
SEASONS = []   # toutes les saisons présentes dans les données, la plus récente en premier
CURRENT_SEASON = None  # la plus récente — celle servie à la racine du site

# Chemin de base absolu du site, à ajuster si le dépôt est renommé (ex. "/" si le
# dépôt s'appelle <pseudo>.github.io, ou si un nom de domaine personnalisé est branché)
SITE_BASE = "/fc-girafon/"

# Pages qui existent en une version par saison (archivées dans un sous-dossier
# pour toutes les saisons sauf la plus récente, qui reste à la racine)
SEASON_PAGES = {"index.html", "calendrier.html", "championnat.html",
                 "coupe.html", "statistiques.html"}

def season_slug(season):
    """'2025 / 2026' -> '2025-2026', utilisé comme nom de sous-dossier d'archive."""
    return season.replace(" / ", "-").replace(" ", "")

# Classement des tours de brassage de la Coupe (toutes saisons), rempli par load()
_BRASSAGE = {"df": pd.DataFrame()}

# Rempli une fois par appel à generate_season() — voir main()
_CTX = {"season_path": ""}  # "" à la racine (saison courante), "2025-2026/" en archive

MOIS_FR = ["janvier","février","mars","avril","mai","juin","juillet","août",
           "septembre","octobre","novembre","décembre"]
JOURS_FR = ["lundi","mardi","mercredi","jeudi","vendredi","samedi","dimanche"]

# ---------------------------------------------------------------------------
# Chargement des données
# ---------------------------------------------------------------------------

def compute_seasons(matchs):
    """Liste de toutes les saisons présentes, la plus récente en premier."""
    seasons = matchs["saison"].dropna().unique().tolist()
    if not seasons:
        return ["2025 / 2026"]
    return sorted(seasons, key=lambda s: int(s.split("/")[0].strip()), reverse=True)

def load():
    matchs = pd.read_csv(DATA / "matchs_2025_2026.csv")
    matchs["date_dt"] = pd.to_datetime(matchs["date"], format="%d/%m/%Y")
    part = pd.read_csv(DATA / "participations_2025_2026.csv")
    effectif = pd.read_csv(DATA / "effectif_template.csv")
    classement = pd.read_csv(DATA / "classement_template.csv")
    annonces = pd.read_csv(DATA / "annonces.csv")
    club_info = pd.read_csv(DATA / "club_info.csv")
    adversaires = pd.read_csv(DATA / "adversaires.csv")
    liens_utiles = pd.read_csv(DATA / "liens_utiles.csv")
    stades = pd.read_csv(DATA / "stades.csv")
    disponibilites = pd.read_csv(DATA / "disponibilites.csv")
    try:
        _BRASSAGE["df"] = pd.read_csv(DATA / "classement_brassage.csv", dtype={"comite": str})
    except (FileNotFoundError, pd.errors.EmptyDataError):
        _BRASSAGE["df"] = pd.DataFrame()
    return matchs, part, effectif, classement, annonces, club_info, adversaires, liens_utiles, stades, disponibilites

# ---------------------------------------------------------------------------
# Utilitaires
# ---------------------------------------------------------------------------

def slugify(name):
    n = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode()
    n = re.sub(r"[^a-zA-Z0-9]+", "-", n).strip("-").lower()
    return n

def alpha_key(name):
    """Clé de tri alphabétique insensible aux accents (ex: 'É' trié comme 'E'),
    pour éviter qu'un nom accentué se retrouve après 'Z' à cause du tri
    Unicode par défaut de Python."""
    return unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode().upper()

def nl2br(text):
    """Convertit les retours à la ligne saisis dans Grist en <br> HTML —
    sans ça, un texte multi-lignes s'affiche collé sur une seule ligne
    (le HTML ignore les sauts de ligne bruts par défaut)."""
    return str(text).replace("\r\n", "\n").replace("\n", "<br>")

def date_fr(dt, with_weekday=False):
    if pd.isna(dt):
        return ""
    s = f"{dt.day:02d} {MOIS_FR[dt.month-1][:3]} {dt.year}"
    if with_weekday:
        s = f"{JOURS_FR[dt.weekday()].capitalize()} {dt.day} {MOIS_FR[dt.month-1]} {dt.year}"
    return s

def initials(name):
    return "".join([w[0] for w in str(name).split()][:2]).upper()

def build_color_map(adversaires):
    m = {}
    for _, r in adversaires.iterrows():
        if pd.notna(r.get("couleur")) and str(r["couleur"]).strip():
            m[r["nom"]] = str(r["couleur"]).strip()
    return m

def team_color(name, color_map):
    """Couleur d'équipe : celle renseignée dans Grist, sinon une couleur stable dérivée du nom
    (le même nom donne toujours la même couleur, contrairement à un tirage aléatoire)."""
    if color_map and name in color_map:
        return color_map[name]
    h = int(hashlib.md5(str(name).encode()).hexdigest(), 16)
    hue = h % 360
    return f"hsl({hue}, 55%, 42%)"

def build_stade_map(stades):
    m = {}
    for _, r in stades.iterrows():
        if pd.notna(r.get("latitude")) and pd.notna(r.get("longitude")):
            m[r["nom"]] = (float(r["latitude"]), float(r["longitude"]))
    return m

def maps_links(lieu, stade_map):
    if not lieu or pd.isna(lieu):
        return "", ""
    from urllib.parse import quote
    coord = stade_map.get(lieu) if stade_map else None
    if coord:
        lat, lon = coord
        maps_url = f"https://www.google.com/maps/search/?api=1&query={lat},{lon}"
        waze_url = f"https://waze.com/ul?ll={lat},{lon}&navigate=yes"
    else:
        q = quote(lieu)
        maps_url = f"https://www.google.com/maps/search/?api=1&query={q}"
        waze_url = f"https://waze.com/ul?q={q}&navigate=yes"
    return maps_url, waze_url

COMPETITION_TIERS = {"Bronze": "#B5651D", "Argent": "#9A9A9A", "Or": "#D9A521",
                      "Brassages": "#6B6B6B", "Départementale": "#2E5FA3"}

def competition_badge(competition):
    if not competition or pd.isna(competition):
        return ""
    tier_color = None
    for tier, color in COMPETITION_TIERS.items():
        if tier in competition:
            tier_color = color
            break
    if not tier_color:
        return ""
    shape = "comp-badge-round" if competition.startswith("Championnat") else "comp-badge-diamond"
    return f'<span class="comp-badge {shape}" style="background:{tier_color};"></span>'

def competition_watermark(competition):
    if not competition or pd.isna(competition):
        return ""
    tier_color = None
    for tier, color in COMPETITION_TIERS.items():
        if tier in competition:
            tier_color = color
            break
    if not tier_color:
        return ""
    label = "CHAMPIONNAT" if competition.startswith("Championnat") else "COUPE"
    return f'<div class="card-watermark" style="color:{tier_color};">{label}</div>'

def build_numero_map(effectif):
    m = {}
    for _, p in effectif.iterrows():
        if pd.notna(p.get("numero")):
            m[p["nom"]] = int(p["numero"])
    return m

def avatar_label(name, numero_map):
    """Affiche le numéro de maillot dans les ronds d'avatar ; initiales en repli si inconnu."""
    if numero_map and name in numero_map:
        return str(numero_map[name])
    return initials(name)

def fmt_stat_unit(value, key):
    value = int(value)
    if key == "buts":
        return f"{value} but" + ("s" if value != 1 else "")
    if key == "passes":
        return f"{value} passe d." if value == 1 else f"{value} passes d."
    return str(value)

def compute_age(date_naissance_str):
    if pd.isna(date_naissance_str) or not str(date_naissance_str).strip():
        return None
    try:
        d = datetime.strptime(str(date_naissance_str).strip(), "%d/%m/%Y").date()
    except ValueError:
        return None
    today = date.today()
    age = today.year - d.year - ((today.month, today.day) < (d.month, d.day))
    return age

def dense_ranks(rows, key):
    """Classement avec gestion des ex-aequo : deux valeurs égales partagent le même rang."""
    ranks = []
    prev_val, prev_rank = None, 0
    for i, r in enumerate(rows):
        if r[key] == prev_val:
            rank = prev_rank
        else:
            rank = i + 1
        ranks.append(rank)
        prev_val, prev_rank = r[key], rank
    return ranks

def medal_html(rank):
    if rank in (1, 2, 3):
        return f'<span class="medal medal-{rank}">{rank}</span>'
    return f'<span class="rank-plain">{rank}</span>'

# ---------------------------------------------------------------------------
# Forme récente (V/N/D des derniers matchs)
# ---------------------------------------------------------------------------

def matchs_comptabilises(matchs):
    """Matchs joués qui comptent pour les stats (exclut les matchs amicaux, qui restent visibles
    au calendrier mais ne doivent influencer ni les stats collectives ni individuelles)."""
    joue = matchs["statut"] == "Joué"
    pas_amical = ~matchs["competition"].fillna("").str.startswith("Amical")
    return matchs[joue & pas_amical]

# ---------------------------------------------------------------------------
# Forme récente (V/N/D des derniers matchs)
# ---------------------------------------------------------------------------

def compute_forme(matchs, n=5):
    joues = matchs_comptabilises(matchs).sort_values("date_dt")
    last = joues.tail(n)
    forme = []
    for _, r in last.iterrows():
        rc = result_class(r)
        forme.append({"result-v": "V", "result-n": "N", "result-d": "D"}.get(rc, "?"))
    return forme

def forme_html(forme):
    if not forme:
        return ""
    dots = "".join(f'<span class="forme-dot forme-{f.lower()}">{f}</span>' for f in forme)
    return f'<div class="forme-strip">{dots}</div>'

# ---------------------------------------------------------------------------
# Top du mois (buteurs / passeurs)
# ---------------------------------------------------------------------------

def compute_top_mois(matchs, part, effectif, key):
    joues = matchs_comptabilises(matchs).dropna(subset=["date_dt"])
    merged = part.merge(joues[["id", "date_dt"]], left_on="match_id", right_on="id", how="inner")
    if len(merged) == 0:
        return None, []
    merged["mois"] = merged["date_dt"].dt.to_period("M")
    candidates = merged[merged[key] > 0]
    if len(candidates) == 0:
        return None, []
    dernier_mois = candidates["mois"].max()
    scope = merged[merged["mois"] == dernier_mois]
    scope = scope[scope["joueur"].notna()]
    agg = scope.groupby("joueur")[key].sum().sort_values(ascending=False)
    top3 = [{"nom": nom, "valeur": int(v)} for nom, v in agg.head(3).items() if v > 0]
    mois_label = f"{MOIS_FR[dernier_mois.month-1].capitalize()} {dernier_mois.year}"
    return mois_label, top3

def mini_podium_html(title, mois_label, top3, accent, numero_map):
    if not top3:
        return f"""
        <div class="mini-podium">
          <div class="mini-podium-head {accent}-head">{title}</div>
          <div class="empty-state">Aucune donnée pour le moment.</div>
        </div>"""
    key = "buts" if accent == "buts" else "passes"
    rows = "".join(f"""
        <div class="mini-podium-row rank-tint-{i+1}">
          {medal_html(i+1)}
          <div class="lb-avatar">{avatar_label(p['nom'], numero_map)}</div>
          <div class="lb-name">{p['nom']}</div>
          <div class="mini-podium-value">{fmt_stat_unit(p['valeur'], key)}</div>
        </div>""" for i, p in enumerate(top3))
    return f"""
    <div class="mini-podium">
      <div class="mini-podium-head {accent}-head">{title} <span class="mini-podium-month">{mois_label}</span></div>
      {rows}
    </div>"""

# ---------------------------------------------------------------------------
# Podium visuel (saison entière, top 3)
# ---------------------------------------------------------------------------

def podium_visual_html(data, key, accent, numero_map):
    top3 = sorted(data, key=lambda d: -d[key])[:3]
    top3 = [p for p in top3 if p[key] > 0]
    if len(top3) < 3:
        return ""
    order = [1, 0, 2]
    heights = {0: 130, 1: 100, 2: 80}
    blocks = []
    for pos in order:
        p = top3[pos]
        blocks.append(f"""
        <div class="podium-block">
          <div class="podium-avatar">{avatar_label(p['nom'], numero_map)}</div>
          <div class="podium-name">{p['nom']}</div>
          <div class="podium-value">{p[key]}</div>
          <div class="podium-stand {accent}-bg" style="height:{heights[pos]}px;">{pos+1}</div>
        </div>""")
    return f'<div class="podium">{"".join(blocks)}</div>'

# ---------------------------------------------------------------------------
# Layout commun
# ---------------------------------------------------------------------------

NAV_ITEMS = [
    ("index.html", "Accueil"),
    ("club.html", "Club"),
    ("calendrier.html", "Calendrier"),
    ("championnat.html", "Championnat"),
    ("coupe.html", "Coupe"),
    ("confrontations.html", "Confrontations"),
    ("effectif.html", "Effectif"),
    ("statistiques.html", "Statistiques"),
    ("disponibilites.html", "Disponibilités"),
]

# Barre de navigation basse, affichée uniquement quand le site est lancé en
# PWA installée sur mobile (voir @media (display-mode: standalone) dans le CSS).
BOTTOM_NAV_ICONS = {
    "index.html": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V21h14V9.5"/></svg>',
    "calendrier.html": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="5" width="18" height="16" rx="2"/><path d="M8 3v4M16 3v4M3 10h18"/></svg>',
    "statistiques.html": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 20V10M12 20V4M20 20v-7"/></svg>',
    "disponibilites.html": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m5 13 4 4L19 7"/></svg>',
    "plus": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 5v14M5 12h14"/></svg>',
}
BOTTOM_NAV_MAIN = ["index.html", "calendrier.html", "statistiques.html", "disponibilites.html"]
BOTTOM_NAV_PLUS = ["club.html", "championnat.html", "coupe.html", "confrontations.html", "effectif.html"]
NAV_LABELS = dict(NAV_ITEMS)

# Rempli une fois par main() puis utilisé par chaque appel à layout()
_STICKY_HTML = {"value": ""}
_LIENS_HTML = {"value": ""}

def build_liens_footer(liens_utiles):
    liens = [
        f'<a href="{r["url"]}" target="_blank" rel="noopener">{r["titre"]}</a>'
        for _, r in liens_utiles.iterrows() if pd.notna(r.get("url")) and str(r["url"]).strip()
    ]
    if not liens:
        return ""
    return f'<div class="footer-liens"><strong>LIENS UTILES</strong> | {" ; ".join(liens)}</div>'

def build_sticky(matchs):
    joues = matchs_comptabilises(matchs).sort_values("date_dt")
    programmes = matchs[matchs["statut"] == "Programmé"].sort_values("date_dt")
    if len(programmes) > 0:
        r = programmes.iloc[0]
        label = "Prochain match"
        opp = r["adversaire"]
        badge = ""
        detail = f'{CLUB} vs {opp} — {date_fr(r["date_dt"])} {r["heure"]}'
    elif len(joues) > 0:
        r = joues.iloc[-1]
        label = "Dernier résultat"
        opp = r["adversaire"]
        rclass = result_class(r)
        letter = {"result-v": "V", "result-n": "N", "result-d": "D"}.get(rclass, "")
        badge = f'<span class="sticky-badge {rclass}">{letter}</span>' if letter else ""
        detail = f'{CLUB} {int(r["score_girafon"])} - {int(r["score_adversaire"])} {opp}'
    else:
        return ""
    return f"""
    <div class="sticky-bar">
      <div class="container sticky-bar-inner">
        <span class="sticky-label">{label}</span>
        {badge}
        <span class="sticky-detail">{detail}</span>
      </div>
    </div>"""

def page_href(page_name):
    """URL absolue d'une page : dans le sous-dossier d'archive pour les pages
    'saison' d'une saison passée, à la racine sinon."""
    if page_name in SEASON_PAGES:
        return f"{SITE_BASE}{_CTX['season_path']}{page_name}"
    return f"{SITE_BASE}{page_name}"

def asset_href(path):
    """URL absolue d'un fichier statique (assets/...), avec un paramètre ?v=hash
    du contenu du fichier pour forcer les navigateurs à le recharger dès qu'il
    change (sinon ils gardent en cache l'ancienne version après un déploiement,
    même quand le reste de la page est à jour)."""
    href = f"{SITE_BASE}{path}"
    try:
        with open(path, "rb") as f:
            v = hashlib.md5(f.read()).hexdigest()[:8]
        return f"{href}?v={v}"
    except OSError:
        return href

def season_select_html(active_page):
    """Un vrai sélecteur : chaque option pointe vers l'URL réelle de la page
    équivalente dans l'autre saison (ou vers son accueil si la page n'existe
    pas en version archivée)."""
    target_page = active_page if active_page in SEASON_PAGES else "index.html"
    options = []
    for s in SEASONS:
        slug_path = "" if s == CURRENT_SEASON else season_slug(s) + "/"
        url = f"{SITE_BASE}{slug_path}{target_page}"
        selected = "selected" if s == SEASON else ""
        options.append(f'<option value="{url}" {selected}>Saison {s}</option>')
    return f"""<div class="season-select">
      <select onchange="window.location.href=this.value">{''.join(options)}</select>
    </div>"""

def layout(title, active, body):
    nav_html = "\n".join(
        f'<a href="{page_href(href)}" class="{"active" if href == active else ""}">{label}</a>'
        for href, label in NAV_ITEMS
    )

    # Barre basse "app" (PWA installée sur mobile uniquement, voir CSS)
    bottom_main_html = "\n".join(
        f'<a href="{page_href(href)}" class="bottomnav-item {"active" if href == active else ""}">'
        f'{BOTTOM_NAV_ICONS[href]}<span>{NAV_LABELS[href]}</span></a>'
        for href in BOTTOM_NAV_MAIN
    )
    plus_active = "active" if active in BOTTOM_NAV_PLUS else ""
    bottom_plus_links = "\n".join(
        f'<a href="{page_href(href)}" class="{"active" if href == active else ""}">{NAV_LABELS[href]}</a>'
        for href in BOTTOM_NAV_PLUS
    )
    bottomnav_html = f"""
    <nav class="bottomnav-app">
      {bottom_main_html}
      <a href="#" class="bottomnav-item {plus_active}" onclick="openModal('plusMenu');return false;">
        {BOTTOM_NAV_ICONS['plus']}<span>Plus</span>
      </a>
    </nav>
    <div class="match-modal plus-sheet" id="plusMenu" onclick="if(event.target===this) closeModal('plusMenu')">
      <div class="match-modal-content plus-sheet-content">
        <div class="modal-topband">
          <span>Plus</span>
          <button class="modal-close" onclick="closeModal('plusMenu')" aria-label="Fermer">&times;</button>
        </div>
        <div class="plus-sheet-links">
          {bottom_plus_links}
        </div>
      </div>
    </div>"""

    sticky = "" if active == "index.html" and not _CTX["season_path"] else _STICKY_HTML["value"]
    logo = asset_href("assets/logo.png")
    manifest = asset_href("assets/manifest.json")
    apple_icon = asset_href("assets/apple-touch-icon.png")
    style = asset_href("assets/style.css")
    home_href = f"{SITE_BASE}index.html"
    return f"""<!doctype html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} — {CLUB}</title>
<link rel="icon" type="image/png" href="{logo}">
<link rel="apple-touch-icon" href="{apple_icon}">
<link rel="manifest" href="{manifest}">
<meta name="theme-color" content="#16171A">
<meta property="og:title" content="{title} — {CLUB}">
<meta property="og:description" content="{CLUB} — FSGT IDF — 94 — résultats, calendrier, effectif et statistiques.">
<meta property="og:image" content="{logo}">
<meta property="og:type" content="website">
<meta name="twitter:card" content="summary">
<meta name="twitter:title" content="{title} — {CLUB}">
<meta name="twitter:image" content="{logo}">
<link rel="stylesheet" href="{style}">
</head>
<body class="page-{active.replace('.html', '')}">
<div class="topbar">
  <div class="topbar-inner">
    <a href="{home_href}" class="brand">
      <img src="{logo}" alt="Blason {CLUB}">
      <div class="brand-name">{CLUB}</div>
    </a>
    <nav class="mainnav">{nav_html}</nav>
    {season_select_html(active)}
    <button class="burger" onclick="toggleMobileNav()" aria-label="Menu">
      <span></span><span></span><span></span>
    </button>
  </div>
  <nav class="mobilenav" id="mobilenav">{nav_html}</nav>
</div>
{sticky}
{body}
<footer>
  <div class="container">
    {CLUB} — FSGT IDF — 94
    {_LIENS_HTML["value"]}
  </div>
</footer>
{bottomnav_html}
<script>
function toggleMobileNav(){{
  document.getElementById('mobilenav').classList.toggle('open');
}}
function openModal(id){{
  var m = document.getElementById(id);
  if(m) m.classList.add('open');
  document.body.style.overflow = 'hidden';
}}
function closeModal(id){{
  var m = document.getElementById(id);
  if(m) m.classList.remove('open');
  document.body.style.overflow = '';
}}
document.addEventListener('keydown', function(e){{
  if(e.key === 'Escape'){{
    document.querySelectorAll('.match-modal.open').forEach(function(m){{ m.classList.remove('open'); }});
    document.body.style.overflow = '';
  }}
}});
</script>
</body>
</html>"""


# ---------------------------------------------------------------------------
# Cards de match
# ---------------------------------------------------------------------------

def result_class(row):
    if row["statut"] != "Joué":
        return "result-a"
    if row["score_girafon"] > row["score_adversaire"]:
        return "result-v"
    if row["score_girafon"] < row["score_adversaire"]:
        return "result-d"
    return "result-n"

def build_participation_summary(part, all_names=None):
    """Résumé buteurs/passeurs/présents/absents par match, pour affichage sur les cards."""
    all_names = set(all_names or [])
    summary = {}
    for match_id, grp in part.groupby("match_id"):
        def fmt(col):
            items = []
            for _, r in grp[grp[col] > 0].sort_values(col, ascending=False).iterrows():
                nom = r["joueur"] if pd.notna(r["joueur"]) else r["joueur_invite"]
                n = int(r[col])
                items.append(f"{nom}" + (f" x{n}" if n > 1 else ""))
            return ", ".join(items)
        presents = []
        for _, r in grp.iterrows():
            nom = r["joueur"] if pd.notna(r["joueur"]) else r["joueur_invite"]
            if nom:
                presents.append(nom)
        absents = sorted(all_names - set(presents))
        summary[match_id] = {
            "buteurs": fmt("buts"), "passeurs": fmt("passes"),
            "presents": ", ".join(presents), "absents": ", ".join(absents),
        }
    return summary

def card_data_attrs(row):
    """Attributs lus par le JS du calendrier (filtres rapides, prochain match)."""
    comp = str(row["competition"]) if pd.notna(row.get("competition")) else ""
    kind = next((k for k in ("Championnat", "Coupe", "Amical") if comp.startswith(k)), "")
    date_iso = row["date_dt"].strftime("%Y-%m-%d") if pd.notna(row.get("date_dt")) else ""
    return f' data-date="{date_iso}" data-statut="{row["statut"]}" data-kind="{kind}"'

def off_card(row):
    """Carte simplifiée pour les journées sans match (vacances, annulé)."""
    label = {"Vacances": "Trêve", "Annulé": "Match annulé"}.get(row["statut"], row["statut"])
    return f"""
    <div class="match-card result-a off-card"{card_data_attrs(row)}>
      <div class="match-card-head"><span class="match-card-comp">{label}</span></div>
      <div class="match-card-body" style="justify-content:center;">
        <span class="status-chip">{date_fr(row['date_dt'])}</span>
      </div>
    </div>"""

RESULT_LABEL = {"result-v": "Victoire", "result-n": "Match nul", "result-d": "Défaite"}

def build_match_modal(modal_id, row, home, away, score_html, result_label, rclass, date_str, heure, lieu, phase, info, color_map, stade_map=None):
    def chip_list(s, cls):
        return "".join(f'<span class="chip {cls}">{n}</span>' for n in s.split(", ") if n)

    sections = []
    if info and info["presents"]:
        sections.append(f'<div class="modal-section"><div class="modal-section-head mj-head">Présents</div><div class="chip-row">{chip_list(info["presents"], "chip-present")}</div></div>')
    if info and info["buteurs"]:
        sections.append(f'<div class="modal-section"><div class="modal-section-head buts-head"><span class="stat-marker buts"></span>Buteurs</div><div class="chip-row">{chip_list(info["buteurs"], "chip-stat")}</div></div>')
    if info and info["passeurs"]:
        sections.append(f'<div class="modal-section"><div class="modal-section-head passes-head"><span class="stat-marker passes"></span>Passeurs</div><div class="chip-row">{chip_list(info["passeurs"], "chip-stat")}</div></div>')
    if info and info["absents"]:
        sections.append(f'<div class="modal-section"><div class="modal-section-head" style="background:#3a3a3a;">Absents</div><div class="chip-row">{chip_list(info["absents"], "chip-absent")}</div></div>')

    home_is_girafon = home == CLUB
    def badge(name, is_girafon):
        if is_girafon:
            return f'<div class="modal-badge girafon"><img src="{asset_href("assets/logo.png")}" alt="{name}"></div>'
        color = team_color(name, color_map)
        return f'<div class="modal-badge" style="background:{color};color:#fff;">{name[:3].upper()}</div>'

    maps_url, waze_url = maps_links(lieu, stade_map)
    directions_html = ""
    if maps_url:
        directions_html = f"""
        <div class="modal-directions">
          <a href="{maps_url}" target="_blank" rel="noopener" class="direction-btn">Google Maps</a>
          <a href="{waze_url}" target="_blank" rel="noopener" class="direction-btn">Waze</a>
        </div>"""

    return f"""
    <div class="match-modal" id="{modal_id}" onclick="if(event.target===this) closeModal('{modal_id}')">
      <div class="match-modal-content">
        <div class="modal-topband {rclass}">
          <span>{competition_badge(row['competition'])} {phase}</span>
          <button class="modal-close" onclick="closeModal('{modal_id}')" aria-label="Fermer">&times;</button>
        </div>
        <div class="modal-body">
          <div class="modal-teams">
            <div class="modal-team-col">{badge(home, home_is_girafon)}<div class="modal-team">{home}</div></div>
            <div class="modal-score-wrap">{f'<div class="result-label {rclass}">{result_label}</div>' if result_label else ''}<div class="modal-score">{score_html}</div></div>
            <div class="modal-team-col">{badge(away, not home_is_girafon)}<div class="modal-team">{away}</div></div>
          </div>
          <div class="modal-meta">{date_str}{' — ' + heure if heure else ''} · {lieu}</div>
          <div class="modal-sections">{''.join(sections) if sections else '<div class="empty-state">Aucun détail enregistré pour ce match.</div>'}</div>
          {directions_html}
        </div>
      </div>
    </div>"""

def match_card(row, part_summary=None, color_map=None, stade_map=None):
    if row["statut"] in ("Vacances", "Annulé") or pd.isna(row.get("adversaire")):
        return off_card(row), ""

    ha_badge = f'<span class="ha-badge {"dom" if row["domicile_exterieur"]=="Domicile" else "ext"}">{"DOM" if row["domicile_exterieur"]=="Domicile" else "EXT"}</span>'
    home = CLUB if row["domicile_exterieur"] == "Domicile" else row["adversaire"]
    away = row["adversaire"] if row["domicile_exterieur"] == "Domicile" else CLUB
    rclass = result_class(row)

    result_label = ""
    if row["statut"] == "Joué":
        hs = row["score_girafon"] if row["domicile_exterieur"] == "Domicile" else row["score_adversaire"]
        as_ = row["score_adversaire"] if row["domicile_exterieur"] == "Domicile" else row["score_girafon"]
        score_html = f"{int(hs)} - {int(as_)}"
        result_label = RESULT_LABEL.get(rclass, "")
        label_html = f'<div class="result-label {rclass}">{result_label}</div>' if result_label else ""
    elif row["statut"] == "Programmé":
        score_html = '<span class="pending">à venir</span>'
        label_html = ""
    else:
        score_html = f'<span class="pending">{row["statut"]}</span>'
        label_html = ""

    date_str = date_fr(row["date_dt"])
    phase = row["phase"] if pd.notna(row.get("phase")) else ""
    lieu = row["lieu"] if pd.notna(row.get("lieu")) else ""
    heure = row["heure"] if pd.notna(row.get("heure")) else ""

    info = None
    lineup_html = ""
    modal_id = f"modal-{row['id']}"
    if part_summary and row["id"] in part_summary:
        info = part_summary[row["id"]]
        lines = []
        if info["buteurs"]:
            lines.append(f'<div class="match-card-line"><span class="stat-marker buts"></span>Buts : {info["buteurs"]}</div>')
        if info["passeurs"]:
            lines.append(f'<div class="match-card-line"><span class="stat-marker passes"></span>Passes D. : {info["passeurs"]}</div>')
        if info["presents"]:
            lines.append(f'<div class="match-card-roster">Effectif : {info["presents"]}</div>')
        if lines:
            lineup_html = f'<div class="match-card-lineup">{"".join(lines)}</div>'

    comp_label = row['competition'] if pd.notna(row['competition']) else 'Trêve'
    modal_html = build_match_modal(modal_id, row, home, away, score_html, result_label, rclass,
                                    date_str, heure, lieu, f"{phase}", info, color_map, stade_map)

    click_attr = f' onclick="openModal(\'{modal_id}\')"' if modal_html else ""
    card_cls = "match-card clickable" if modal_html else "match-card"

    def team_cell(name, extra_cls):
        if name == CLUB:
            return f'<div class="match-card-team girafon-cell {extra_cls}"><img class="girafon-watermark" src="{asset_href("assets/logo.png")}" alt="">{name}</div>'
        return f'<div class="match-card-team {extra_cls}">{name}</div>'

    card_html = f"""
    <div class="{card_cls} {rclass}"{click_attr}{card_data_attrs(row)}>
      {competition_watermark(row['competition'])}
      <div class="match-card-head">
        <span class="match-card-comp">{competition_badge(row['competition'])}{row['competition'] if pd.notna(row['competition']) else 'Trêve'}</span>
        <span>{phase} {ha_badge}</span>
      </div>
      <div class="match-card-body">
        {team_cell(home, "home")}
        <div class="match-card-score-wrap">
          {label_html}
          <div class="match-card-score">{score_html}</div>
        </div>
        {team_cell(away, "")}
      </div>
      {lineup_html}
      <div class="match-card-foot">
        <span>{date_str}{' — ' + heure if heure else ''}</span>
        <span>{lieu}</span>
      </div>
      {'<div class="match-card-toggle">Voir la fiche complète</div>' if modal_html else ''}
    </div>"""
    return card_html, modal_html

def match_grid(rows, part_summary=None, color_map=None, stade_map=None):
    if len(rows) == 0:
        return '<div class="empty-state">Aucun match pour le moment.</div>'
    cards, modals = [], []
    for _, r in rows.iterrows():
        c, m = match_card(r, part_summary, color_map, stade_map)
        cards.append(c)
        if m:
            modals.append(m)
    return f'<div class="match-grid">{"".join(cards)}</div>{"".join(modals)}'

# ---------------------------------------------------------------------------
# Frise "À venir" (accueil) : matchs, trêves et anniversaires des 6 prochaines semaines
# ---------------------------------------------------------------------------

A_VENIR_JOURS = 42

def prochain_anniversaire(date_naissance_str, today):
    """(date du prochain anniversaire, âge fêté), ou None si date absente/invalide."""
    try:
        n = datetime.strptime(str(date_naissance_str).strip(), "%d/%m/%Y").date()
    except ValueError:
        return None
    for annee in (today.year, today.year + 1):
        try:
            d = n.replace(year=annee)
        except ValueError:  # né un 29 février
            d = date(annee, 3, 1)
        if d >= today:
            return d, annee - n.year

def a_venir_html(matchs, effectif, color_map, stade_map, today=None):
    today = today or date.today()
    fin = today + pd.Timedelta(days=A_VENIR_JOURS)

    def txt(row, key):
        return str(row[key]) if pd.notna(row.get(key)) else ""

    events, modals = [], []  # events : (date, ordre, type, données)
    treve = None
    for _, r in matchs.dropna(subset=["date_dt"]).sort_values("date_dt").iterrows():
        d = r["date_dt"].date()
        if d < today or d > fin:
            continue
        if r["statut"] == "Vacances":
            # Les semaines de trêve qui se suivent sont regroupées sur une ligne
            if treve:
                treve["fin"] = d
            else:
                treve = {"fin": d}
                events.append((d, 1, "treve", treve))
            continue
        treve = None
        if r["statut"] != "Joué" and txt(r, "adversaire"):
            events.append((d, 1, "match", r))

    for _, p in effectif.iterrows():
        anniv = prochain_anniversaire(p.get("date_naissance"), today)
        if anniv and anniv[0] <= fin:
            events.append((anniv[0], 0, "anniv", (p["nom"], anniv[1])))

    if not events:
        return ""

    mois = {}
    for d, _, kind, data in sorted(events, key=lambda e: (e[0], e[1])):
        attrs, cls, pill = "", "", ""
        if kind == "anniv":
            titre, sous, cls = f"🎂 {data[0]}", f"{data[1]} ans", "anniv"
        elif kind == "treve":
            titre, sous, cls = "Trêve", "Pas de match", "treve"
            if data["fin"] > d:
                fin_mois = f" {MOIS_FR[data['fin'].month-1]}" if data["fin"].month != d.month else ""
                titre = f"Trêve jusqu'au {data['fin'].day}{fin_mois}"
        else:
            r = data
            comp = txt(r, "competition")
            if comp.startswith("Coupe"):
                cls, label = "coupe", "COUPE"
            elif comp.startswith("Championnat"):
                cls, label = "champ", "CHAMP."
            else:
                cls, label = "champ", "AMICAL" if comp.startswith("Amical") else ""
            pill = f'<span class="avenir-pill">{label}</span>' if label else ""
            titre = r["adversaire"]
            details = [txt(r, "heure"), txt(r, "lieu")]
            if cls == "coupe":
                details.append(txt(r, "phase"))
            sous = " · ".join(x for x in details if x)
            if r["statut"] != "Programmé":
                sous = f'{r["statut"]} · {sous}'
            modal_id = f"modal-{r['id']}"
            _, modal = match_card(r, None, color_map, stade_map)
            if modal:
                # match pas encore joué : pas de message "aucun détail enregistré"
                modals.append(modal.replace('<div class="empty-state">Aucun détail enregistré pour ce match.</div>', ""))
                attrs = f' role="button" tabindex="0" onclick="openModal(\'{modal_id}\')" onkeydown="if(event.key===\'Enter\') openModal(\'{modal_id}\')"'
                cls += " clickable"
        mois.setdefault((d.year, d.month), []).append(f"""
          <div class="avenir-row">
            <div class="avenir-date"><small>{JOURS_FR[d.weekday()][:3]}</small>{d.day}</div>
            <div class="avenir-card {cls}"{attrs}>
              <div class="avenir-txt"><b>{titre}</b><span>{sous}</span></div>
              {pill}
            </div>
          </div>""")

    blocs = "".join(
        f'<div class="avenir-mois"><h3>{MOIS_FR[m-1]}</h3>{"".join(rows)}</div>'
        for (_, m), rows in mois.items()
    )
    return f"""
    <div class="section avenir">
      <div class="container">
        <div class="section-head"><h2>À venir</h2></div>
        <div class="avenir-grid">{blocs}</div>
      </div>
    </div>{"".join(modals)}"""

# ---------------------------------------------------------------------------
# Page Accueil
# ---------------------------------------------------------------------------

def annonces_actives(annonces):
    """Ne garde que les annonces dont la date de publication est passée (ou
    absente) et dont la date d'expiration n'est pas encore atteinte (ou absente)."""
    today = date.today()

    def parse(value):
        value = str(value).strip()
        if not value or value.lower() == "nan":
            return None
        try:
            return datetime.strptime(value, "%d/%m/%Y").date()
        except ValueError:
            return None

    def is_active(row):
        pub = parse(row.get("date_publication"))
        exp = parse(row.get("date_expiration"))
        if pub is not None and pub > today:
            return False
        if exp is not None and exp < today:
            return False
        return True

    if len(annonces) == 0:
        return annonces
    return annonces[annonces.apply(is_active, axis=1)]


def video_html(path):
    """Lecteur vidéo vertical (affiche = .jpg de même nom, pas de lecture auto).
    `path` est relatif à assets/ (ex. "video/brassages-2026.mp4"). Vide si absent."""
    if path is None or str(path).strip() in ("", "nan"):
        return ""
    path = str(path).strip().lstrip("/")
    poster = path.rsplit(".", 1)[0] + ".jpg"
    return (f'<div class="video-wrap"><video controls playsinline preload="none" '
            f'poster="{asset_href("assets/" + poster)}" src="{asset_href("assets/" + path)}">'
            f'Ton navigateur ne lit pas les vidéos.</video></div>')


def render_index(matchs, part, annonces, effectif, color_map, stade_map):
    annonces = annonces_actives(annonces)
    part_summary = build_participation_summary(part, effectif['nom'].tolist())
    joues = matchs_comptabilises(matchs).sort_values("date_dt")
    programmes = matchs[matchs["statut"] == "Programmé"].sort_values("date_dt")

    if len(programmes) > 0:
        hero_row = programmes.iloc[0]
        hero_label = "Prochain match"
    else:
        hero_row = joues.iloc[-1]
        hero_label = "Dernier résultat"

    home = CLUB if hero_row["domicile_exterieur"] == "Domicile" else hero_row["adversaire"]
    away = hero_row["adversaire"] if hero_row["domicile_exterieur"] == "Domicile" else CLUB
    home_is_girafon = hero_row["domicile_exterieur"] == "Domicile"

    if hero_row["statut"] == "Joué":
        hs = hero_row["score_girafon"] if home_is_girafon else hero_row["score_adversaire"]
        as_ = hero_row["score_adversaire"] if home_is_girafon else hero_row["score_girafon"]
        center = f'<div class="matchup-vs">{int(hs)} - {int(as_)}</div>'
    else:
        center = '<div class="matchup-vs">VS</div>'

    date_str = date_fr(hero_row["date_dt"], with_weekday=True)
    meta = f'<span>{date_str}</span><span>{hero_row["heure"]}</span><span>{hero_row["lieu"]}</span>'

    def badge(name, is_girafon):
        if is_girafon:
            return '<div class="crest-badge girafon"><img src="{}" alt="{}"></div>'.format(asset_href('assets/logo.png'), name)
        color = team_color(name, color_map)
        return f'<div class="crest-badge" style="background:{color};color:#fff;">{name[:3].upper()}</div>'

    forme = compute_forme(matchs)
    hero_maps_url, hero_waze_url = maps_links(hero_row.get("lieu"), stade_map)
    hero_directions_html = f"""
        <div class="hero-directions">
          <a href="{hero_maps_url}" target="_blank" rel="noopener">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0Z"/><circle cx="12" cy="10" r="3"/></svg>
            Google Maps
          </a>
          <a href="{hero_waze_url}" target="_blank" rel="noopener">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 17h14M5 17a2 2 0 1 0 4 0m6 0a2 2 0 1 0 4 0M5 17l1.5-6.5A3 3 0 0 1 9.4 8h5.2a3 3 0 0 1 2.9 2.5L19 17"/></svg>
            Waze
          </a>
        </div>""" if hero_maps_url else ""

    hero_html = f"""
    <div class="hero">
      <div class="container">
        <div class="hero-label">{hero_label.upper()} — {hero_row['competition']}</div>
        <div class="matchup">
          <div class="matchup-side home">
            {badge(home, home_is_girafon)}
            <div class="matchup-name">{home}</div>
          </div>
          <div class="matchup-center">
            {center}
            <div class="matchup-meta">{meta}</div>
            {hero_directions_html}
          </div>
          <div class="matchup-side away">
            {badge(away, not home_is_girafon)}
            <div class="matchup-name">{away}</div>
          </div>
        </div>
        {forme_html(forme)}
      </div>
      <div class="hero-notch"></div>
    </div>"""

    if len(annonces) == 0:
        annonces_html = '<div class="empty-state">Aucune annonce publiée pour le moment.</div>'
    else:
        annonces_sorted = annonces.copy()
        annonces_sorted["_date_tri"] = pd.to_datetime(
            annonces_sorted["date_publication"], format="%d/%m/%Y", errors="coerce"
        )
        annonces_sorted = annonces_sorted.sort_values("_date_tri", ascending=False, na_position="last")
        annonces_html = "\n".join(
            f"""<div class="announce{' has-video' if video_html(r.get('video')) else ''}">
                  <div class="announce-date">{r['date_publication']}</div>
                  <div class="announce-title">{r['titre']}</div>
                  <div class="announce-text">{nl2br(r['texte'])}</div>
                  {video_html(r.get('video'))}
                </div>"""
            for _, r in annonces_sorted.iterrows()
        )

    recents = joues.sort_values("date_dt", ascending=False).head(3)

    numero_map = build_numero_map(effectif)
    indiv = compute_individuelles(matchs, part, effectif)
    mois_buts, top_buts = compute_top_mois(matchs, part, effectif, "buts")
    mois_passes, top_passes = compute_top_mois(matchs, part, effectif, "passes")

    # Pas de frise sur l'accueil d'une saison archivée
    a_venir = "" if _CTX["season_path"] else a_venir_html(matchs, effectif, color_map, stade_map)

    body = hero_html + a_venir + f"""
    <div class="section{' alt' if a_venir else ''}">
      <div class="container">
        <div class="section-head"><h2>Annonces</h2></div>
        {annonces_html}
      </div>
    </div>
    <div class="section{'' if a_venir else ' alt'}">
      <div class="container">
        <div class="section-head"><h2>Derniers résultats</h2>
          <a class="count" href="{page_href('calendrier.html')}">Voir tout le calendrier →</a>
        </div>
        {match_grid(recents, part_summary, color_map, stade_map)}
      </div>
    </div>
    <div class="section{' alt' if a_venir else ''}">
      <div class="container">
        <div class="section-head"><h2>Top du mois</h2></div>
        <div class="stat-cols-2">
          {mini_podium_html("Buteurs", mois_buts, top_buts, "buts", numero_map)}
          {mini_podium_html("Passeurs", mois_passes, top_passes, "passes", numero_map)}
        </div>
      </div>
    </div>"""
    return layout("Accueil", "index.html", body)

# ---------------------------------------------------------------------------
# Page Club
# ---------------------------------------------------------------------------

def render_club(club_info, stades):
    info = club_info.iloc[0] if len(club_info) > 0 else {}

    def field(name, empty_msg):
        val = info.get(name) if hasattr(info, "get") else None
        if val is not None and pd.notna(val) and str(val).strip():
            return f'<p class="club-histoire-text">{nl2br(val)}</p>'
        return f'<div class="empty-state">{empty_msg}</div>'

    histoire_html = field("histoire", "L'histoire du club n'a pas encore été renseignée.")
    historique_html = field("historique", "Aucun historique renseigné pour le moment.")

    terrain = info.get("terrain_principal") if hasattr(info, "get") else None
    jour = info.get("jour_match_habituel") if hasattr(info, "get") else None
    infos = []
    if pd.notna(jour) and str(jour).strip():
        infos.append(("Jour de match habituel", jour))
    if pd.notna(terrain) and str(terrain).strip():
        infos.append(("Terrain principal", terrain))

    infos_html = "".join(
        f'<div class="info-card"><div class="info-card-label">{label}</div><div class="info-card-value">{value}</div></div>'
        for label, value in infos
    ) or '<div class="empty-state">Aucune info pratique renseignée pour le moment.</div>'

    stades_html = "".join(
        f'<div class="info-card"><div class="info-card-label">{r["nom"]}</div>'
        f'<a class="info-card-value" style="font-size:13px;" href="https://www.google.com/maps/search/?api=1&query={r["latitude"]},{r["longitude"]}" target="_blank" rel="noopener">Voir sur la carte</a></div>'
        for _, r in stades.iterrows() if pd.notna(r.get("latitude")) and pd.notna(r.get("longitude"))
    ) or '<div class="empty-state">Aucun stade renseigné pour le moment.</div>'

    body = f"""
    <div class="section">
      <div class="container">
        <div class="club-hero">
          <img src="{asset_href("assets/logo.png")}" alt="Blason {CLUB}" class="club-crest">
          <div>
            <h1 class="club-title">{CLUB}</h1>
            <div class="club-sub">FSGT IDF — 94</div>
          </div>
        </div>

        <div class="section-head" style="margin-top:32px;"><h2>Histoire</h2></div>
        {histoire_html}

        <div class="section-head" style="margin-top:32px;"><h2>Historique</h2></div>
        {historique_html}

        <div class="section-head" style="margin-top:32px;"><h2>Infos pratiques</h2></div>
        <div class="info-card-grid">{infos_html}</div>

        <div class="section-head" style="margin-top:32px;"><h2>Stades</h2></div>
        <div class="info-card-grid">{stades_html}</div>
      </div>
    </div>"""
    return layout("Club", "club.html", body)

# ---------------------------------------------------------------------------
# Page Calendrier
# ---------------------------------------------------------------------------

CALENDRIER_JS = """
(function(){
  var cards = Array.prototype.slice.call(document.querySelectorAll('.match-grid .match-card'));
  if(!cards.length) return;
  var next = document.querySelector('.match-grid .match-card[data-statut="Programmé"]');
  var bar = document.getElementById('cal-filters');
  var fab = document.getElementById('cal-next-btn');
  var countEl = document.getElementById('cal-count');
  var chips = Array.prototype.slice.call(document.querySelectorAll('.cal-chip'));
  var total = cards.length;
  var state = {statut: null, kind: null};
  var moved = false;

  if(next){
    next.classList.add('is-next');
    var tag = document.createElement('div');
    tag.className = 'next-tag';
    tag.textContent = 'Prochain match';
    next.insertBefore(tag, next.firstChild);
  }

  function stickyH(){
    var sb = document.querySelector('.sticky-bar');
    return sb ? sb.offsetHeight : 0;
  }
  function setTop(){
    document.documentElement.style.setProperty('--cal-top', stickyH() + 'px');
  }
  function offset(){
    return stickyH() + (bar ? bar.offsetHeight : 0) + 20;
  }
  function scrollToCard(card, smooth){
    if(!card) return;
    var y = Math.max(0, card.getBoundingClientRect().top + window.pageYOffset - offset());
    try { window.scrollTo({top: y, behavior: smooth ? 'smooth' : 'instant'}); }
    catch(e){ window.scrollTo(0, y); }
  }
  function isHidden(c){ return c.classList.contains('cal-hidden'); }

  function updateFab(){
    if(!fab || !next) return;
    if(isHidden(next)){ fab.classList.remove('show'); return; }
    var r = next.getBoundingClientRect();
    var up = r.bottom < offset();
    var down = r.top > window.innerHeight;
    fab.classList.toggle('show', up || down);
    fab.classList.toggle('up', up);
  }
  var ticking = false;
  window.addEventListener('scroll', function(){
    if(ticking) return;
    ticking = true;
    window.requestAnimationFrame(function(){ ticking = false; updateFab(); });
  }, {passive: true});
  window.addEventListener('resize', function(){ setTop(); updateFab(); });

  function apply(){
    var shown = 0;
    cards.forEach(function(c){
      var ok = (!state.statut || c.getAttribute('data-statut') === state.statut) &&
               (!state.kind || c.getAttribute('data-kind') === state.kind);
      c.classList.toggle('cal-hidden', !ok);
      if(ok) shown++;
    });
    chips.forEach(function(b){
      var on = state[b.getAttribute('data-group')] === b.getAttribute('data-value');
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
    if(countEl){
      var filtered = state.statut || state.kind;
      countEl.textContent = filtered ? (shown + ' / ' + total + ' rencontres') : (total + ' rencontres');
    }
    updateFab();
  }

  if(bar){
    bar.addEventListener('click', function(e){
      var b = e.target.closest ? e.target.closest('.cal-chip') : null;
      if(!b) return;
      var g = b.getAttribute('data-group'), v = b.getAttribute('data-value');
      state[g] = (state[g] === v) ? null : v;
      apply();
      var vis = cards.filter(function(c){ return !isHidden(c); });
      var target = (next && !isHidden(next)) ? next : vis[vis.length - 1];
      scrollToCard(target, false);
    });
  }
  if(fab){
    fab.addEventListener('click', function(){ scrollToCard(next, true); });
  }

  ['touchstart', 'wheel', 'mousedown', 'keydown'].forEach(function(ev){
    window.addEventListener(ev, function(){ moved = true; }, {passive: true, once: true});
  });

  setTop();
  apply();
  var nav = (performance.getEntriesByType && performance.getEntriesByType('navigation')[0]) || {};
  var skip = location.hash || nav.type === 'back_forward';
  if(next && !skip){
    scrollToCard(next, false);
    window.addEventListener('load', function(){
      setTop();
      if(!moved) scrollToCard(next, false);
      updateFab();
    });
  }
})();
"""

def render_calendrier(matchs, part, effectif, color_map, stade_map):
    part_summary = build_participation_summary(part, effectif['nom'].tolist())
    ordered = matchs.sort_values("date_dt")

    chips = [
        ("statut", "Programmé", "À venir"),
        ("statut", "Joué", "Joués"),
        ("kind", "Championnat", "Championnat"),
        ("kind", "Coupe", "Coupe"),
    ]
    if ordered["competition"].fillna("").str.startswith("Amical").any():
        chips.append(("kind", "Amical", "Amical"))
    chips_html = ""
    for i, (group, value, label) in enumerate(chips):
        if i > 0 and group != chips[i - 1][0]:
            chips_html += '<span class="cal-sep"></span>'
        chips_html += (f'<button type="button" class="cal-chip" data-group="{group}" '
                       f'data-value="{value}" aria-pressed="false">{label}</button>')

    arrow = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M12 5v14M5 12l7 7 7-7"/></svg>'
    body = f"""
    <div class="section">
      <div class="container">
        <div class="section-head">
          <h2>Résultats &amp; calendrier — saison {SEASON}</h2>
          <span class="count" id="cal-count">{len(ordered)} rencontres</span>
        </div>
        <div class="cal-filters" id="cal-filters" role="group" aria-label="Filtres rapides">{chips_html}</div>
        <p class="hint-text">Clique sur un match pour voir ses détails.</p>
        {match_grid(ordered, part_summary, color_map, stade_map)}
      </div>
    </div>
    <button type="button" class="cal-next-btn" id="cal-next-btn">{arrow}<span>Prochain match</span></button>
    <script>{CALENDRIER_JS}</script>"""
    return layout("Résultats & calendrier", "calendrier.html", body)

# ---------------------------------------------------------------------------
# Page Championnat (sous-onglets Championnat 1 / Championnat 2)
# ---------------------------------------------------------------------------

def classement_table(classement, championnat_label):
    rows = classement[classement["championnat"] == championnat_label] if "championnat" in classement.columns else classement.iloc[0:0]
    if len(rows) == 0:
        return '<div class="empty-state">Aucun classement pour le moment — sera mis à jour après la première journée.</div>'
    trs = []
    for _, r in rows.sort_values("classement").iterrows():
        self_cls = "self-team" if str(r["equipe"]).strip().upper() == CLUB.upper() else ""
        trs.append(f"""<tr class="{self_cls}">
          <td class="num">{int(r['classement'])}</td>
          <td>{r['equipe']}</td>
          <td class="num">{r['matchs_joues']}</td>
          <td class="num">{r['points']}</td>
          <td class="num">{r['diff_buts']:+d}</td>
          <td class="num">{r['victoires']}</td>
          <td class="num">{r['nuls']}</td>
          <td class="num">{r['defaites']}</td>
          <td class="num">{r['forfaits']}</td>
          <td class="num">{r['buts_pour']}</td>
          <td class="num">{r['buts_contre']}</td>
          <td class="num">{r['unites_administratives']}</td>
        </tr>""")
    return f"""<div class="table-scroll"><table class="data classement-table">
      <thead><tr>
        <th class="num">#</th><th>Équipe</th><th class="num">MJ</th><th class="num">Pts</th><th class="num">Diff.</th>
        <th class="num">V</th><th class="num">N</th><th class="num">D</th><th class="num">F</th>
        <th class="num">BP</th><th class="num">BC</th><th class="num">U.A.</th>
      </tr></thead>
      <tbody>{''.join(trs)}</tbody>
    </table></div>"""

def render_championnat(matchs, classement, part, effectif, color_map, stade_map):
    part_summary = build_participation_summary(part, effectif['nom'].tolist())

    # Championnat 2 en premier (onglet de gauche), puis Championnat 1
    competitions = sorted(
        matchs[matchs["competition"].str.startswith("Championnat", na=False)]["competition"].dropna().unique().tolist(),
        reverse=True,
    )

    if not competitions:
        body = f"""
        <div class="section">
          <div class="container">
            <div class="section-head"><h2>Championnat</h2></div>
            <div class="empty-state">Les championnats de cette saison n'ont pas encore été déterminés.</div>
          </div>
        </div>"""
        return layout("Championnat", "championnat.html", body)

    tabs_html = "".join(
        f'<button class="{"active" if i == 0 else ""}" onclick="showSub(\'c{i}\')">{comp.replace(" | ", " — ")}</button>'
        for i, comp in enumerate(competitions)
    )
    panels_html = "".join(f"""
        <div id="c{i}" class="subpanel {'active' if i == 0 else ''}">
          <div class="section-head"><h2>Classement</h2></div>
          {classement_table(classement, comp)}
          <div class="section-head" style="margin-top:32px;"><h2>Résultats &amp; calendrier</h2></div>
          {match_grid(matchs[matchs["competition"] == comp].sort_values("date_dt"), part_summary, color_map, stade_map)}
        </div>""" for i, comp in enumerate(competitions))

    body = f"""
    <div class="section">
      <div class="container">
        <div class="subtabs">{tabs_html}</div>
        <p class="hint-text">Clique sur un match pour voir ses détails.</p>
        {panels_html}
      </div>
    </div>
    <script>
    function showSub(id){{
      document.querySelectorAll('.subpanel').forEach(p => p.classList.remove('active'));
      document.querySelectorAll('.subtabs button').forEach(b => b.classList.remove('active'));
      document.getElementById(id).classList.add('active');
      event.target.classList.add('active');
    }}
    </script>"""
    return layout("Championnat", "championnat.html", body)

# ---------------------------------------------------------------------------
# Page Coupe
# ---------------------------------------------------------------------------

ZONES = [  # (nom, rang max, libellé, classe css)
    ("Or", 64, "Coupe régionale Or", "or"),
    ("Argent", 128, "Coupe régionale Argent", "argent"),
    ("Bronze", 192, "Coupe régionale Bronze", "bronze"),
    ("Départementale", 10**6, "Coupe départementale", "dep"),
]
BRASSAGE_COMP = "Coupe | Brassages"
BRASSAGE_VIDEO = "video/brassages-2026.mp4"

def _fmt_num(v, decimals=2):
    """3.0 -> '3', 2.75 -> '2,75' (virgule française)."""
    if pd.isna(v):
        return "–"
    v = round(float(v), decimals)
    return (f"{v:.{decimals}f}".rstrip("0").rstrip(".") if v != int(v) else str(int(v))).replace(".", ",")

def brassage_ranking_html(rows):
    """Classement complet du brassage de Coupe : zones colorées, FC Girafon en
    évidence, vue 'autour de nous' par défaut + recherche + filtre par zone."""
    rows = rows.sort_values("rang")
    total = len(rows)
    arrete = next((str(a) for a in rows["arrete"] if str(a) not in ("", "nan")), "")
    me = rows[rows["equipe"].str.strip().str.upper() == CLUB.upper()]
    my_rank = int(me.iloc[0]["rang"]) if len(me) else None

    # Récap FC Girafon
    recap = ""
    if len(me):
        m = me.iloc[0]
        recap = f"""<div class="brs-me">
          <div class="brs-me-rank">{my_rank}<sup>e</sup><span>sur {total}</span></div>
          <div class="brs-me-text"><strong>{CLUB}</strong><br>
            {int(m['g'])} victoires en {int(m['j'])} matchs · {int(m['pour'])} buts pour, {int(m['contre'])} contre</div>
        </div>"""

    zone_counts = {z[0]: int((rows["zone"] == z[0]).sum()) for z in ZONES}
    legend = "".join(
        f'<button type="button" class="brs-chip z-{cls}" data-zone="{name}">{lab.replace("Coupe régionale ", "").replace("Coupe départementale", "Départementale")} <span>{zone_counts[name]}</span></button>'
        for name, _, lab, cls in ZONES if zone_counts[name])
    zone_cls = {z[0]: z[3] for z in ZONES}
    zone_lab = {z[0]: z[2] for z in ZONES}

    trs, last_zone = [], None
    for _, r in rows.iterrows():
        z = r["zone"] if r["zone"] in zone_cls else "Départementale"
        if z != last_zone:
            first = int(r["rang"])
            trs.append(f'<tr class="brs-zone z-{zone_cls[z]}" data-zone="{z}"><td colspan="11">{zone_lab[z]}</td></tr>')
            last_zone = z
        is_me = str(r["equipe"]).strip().upper() == CLUB.upper()
        rk = int(r["rang"])
        trs.append(f"""<tr class="brs-row z-{zone_cls[z]}{' brs-self' if is_me else ''}" data-zone="{z}" data-rank="{rk}" data-name="{str(r['equipe']).lower()} {r['comite']}">
          <td class="num rk">{rk}</td>
          <td class="tm">{r['equipe']}<small> ({r['comite']})</small></td>
          <td class="num strong">{_fmt_num(r['pts_m'])}</td>
          <td class="num">{_fmt_num(r['diff_m'])}</td>
          <td class="num">{int(r['j'])}</td>
          <td class="num">{int(r['g'])}</td>
          <td class="num">{int(r['n'])}</td>
          <td class="num">{int(r['p'])}</td>
          <td class="num">{int(r['fp'])}</td>
          <td class="num">{int(r['pour'])}</td>
          <td class="num">{int(r['contre'])}</td>
        </tr>""")

    return f"""
    <div class="brs" id="brs" data-me="{my_rank or 0}">
      {recap}
      <p class="hint-text">Classement des 4 tours de brassage{f", arrêté le {arrete}" if arrete else ""}. Les équipes sont classées par points par match, puis différence de buts par match.</p>
      <div class="brs-tools">
        <input type="search" id="brs-q" class="brs-search" placeholder="Chercher une équipe ou un comité (94, 75…)" autocomplete="off">
        <div class="brs-chips">{legend}</div>
      </div>
      <div class="table-scroll brs-scroll"><table class="data brs-table">
        <thead><tr>
          <th class="num">#</th><th>Équipe</th><th class="num">Pts/M</th><th class="num">Diff/M</th>
          <th class="num">J</th><th class="num">V</th><th class="num">N</th><th class="num">D</th><th class="num">F</th>
          <th class="num">BP</th><th class="num">BC</th>
        </tr></thead>
        <tbody>{''.join(trs)}</tbody>
      </table></div>
      <div class="brs-foot">
        <button type="button" id="brs-toggle" class="brs-btn">Voir le classement complet ({total} équipes)</button>
        <span id="brs-count" class="hint-text"></span>
      </div>
    </div>
    <script>
    (function(){{
      var box = document.getElementById('brs'); if(!box) return;
      var me = parseInt(box.dataset.me, 10) || 0;
      var rows = box.querySelectorAll('tr.brs-row'), heads = box.querySelectorAll('tr.brs-zone');
      var q = document.getElementById('brs-q'), btn = document.getElementById('brs-toggle'), cnt = document.getElementById('brs-count');
      var chips = box.querySelectorAll('.brs-chip'), full = false, zone = '';
      function apply(){{
        var term = q.value.trim().toLowerCase(), shown = 0;
        var around = !full && !term && !zone && me;
        var shownZones = {{}};
        rows.forEach(function(r){{
          var rk = parseInt(r.dataset.rank, 10), ok = true;
          if(around) ok = Math.abs(rk - me) <= 6 || rk <= 3;
          if(zone && r.dataset.zone !== zone) ok = false;
          if(term && r.dataset.name.indexOf(term) < 0) ok = false;
          r.style.display = ok ? '' : 'none';
          if(ok){{ shown++; shownZones[r.dataset.zone] = 1; }}
        }});
        heads.forEach(function(h){{ h.style.display = (!around && shownZones[h.dataset.zone]) ? '' : 'none'; }});
        var sc = box.querySelector('.brs-scroll');
        sc.classList.toggle('brs-tall', !around);
        btn.textContent = around ? 'Voir le classement complet ({total} équipes)' : (term || zone ? 'Revenir à la vue réduite' : 'Revenir à la vue réduite');
        btn.style.display = (term || zone) && !full ? 'none' : '';
        cnt.textContent = around ? 'Les 3 premiers et les équipes autour de nous.' : shown + ' équipe' + (shown > 1 ? 's' : '') + ' affichée' + (shown > 1 ? 's' : '');
      }}
      btn.addEventListener('click', function(){{ full = !full; if(!full){{ q.value=''; zone=''; chips.forEach(function(c){{c.classList.remove('on');}}); }} apply(); }});
      q.addEventListener('input', apply);
      chips.forEach(function(c){{ c.addEventListener('click', function(){{
        var z = c.dataset.zone; zone = (zone === z) ? '' : z;
        chips.forEach(function(x){{ x.classList.toggle('on', x.dataset.zone === zone); }}); apply();
      }}); }});
      apply();
    }})();
    </script>"""

def render_coupe(matchs, part, effectif, color_map, stade_map):
    part_summary = build_participation_summary(part, effectif['nom'].tolist())
    coupe = matchs[matchs["competition"].str.startswith("Coupe", na=False)].sort_values("date_dt")
    brass_matchs = coupe[coupe["competition"] == BRASSAGE_COMP]
    autres = coupe[coupe["competition"] != BRASSAGE_COMP]

    ranking = _BRASSAGE["df"]
    ranking = ranking[ranking["saison"] == SEASON] if len(ranking) and "saison" in ranking.columns else ranking.iloc[0:0]

    if len(ranking):
        # Bloc "Tours de brassage" : vidéo, résultats, classement complet
        # (uniquement pour la saison à laquelle appartient le classement)
        saison_courte = SEASON.replace(" ", "")
        brassage_html = f"""
    <div class="section">
      <div class="container">
        <div class="section-head">
          <h2>Tours de brassage {saison_courte}</h2>
          <span class="count">{len(brass_matchs)} rencontres</span>
        </div>
        {video_html(BRASSAGE_VIDEO)}
        <p class="hint-text">Clique sur un match pour voir ses détails.</p>
        {match_grid(brass_matchs, part_summary, color_map, stade_map)}
      </div>
    </div>
    <div class="section alt">
      <div class="container">
        <div class="section-head"><h2>Classement du brassage</h2></div>
        {brassage_ranking_html(ranking)}
      </div>
    </div>"""
        reste = autres
    else:
        brassage_html = ""
        reste = coupe

    reste_html = ""
    if len(reste) or not brassage_html:
        reste_html = f"""
    <div class="section">
      <div class="container">
        <div class="section-head">
          <h2>Coupe</h2>
          <span class="count">{len(reste)} rencontres</span>
        </div>
        <p class="hint-text">Clique sur un match pour voir ses détails.</p>
        {match_grid(reste, part_summary, color_map, stade_map)}
      </div>
    </div>"""
    return layout("Coupe", "coupe.html", brassage_html + reste_html)

# ---------------------------------------------------------------------------
# Page Effectif + fiches joueurs
# ---------------------------------------------------------------------------

def player_card(p, linked=True, show_phrase=False):
    numero_bg = f'<span class="player-number-bg">#{int(p["numero"])}</span>' if pd.notna(p.get("numero")) else ""
    postes = [x.strip() for x in str(p["poste"]).split(",")] if pd.notna(p.get("poste")) else []
    postes_html = " ".join(f'<span class="poste-chip">{poste}</span>' for poste in postes)
    phrase = ""
    if show_phrase and pd.notna(p.get("phrase")) and str(p["phrase"]).strip():
        phrase = f'<div class="player-phrase">{p["phrase"]}</div>'
    age_html = ""
    age = compute_age(p.get("date_naissance"))
    if age is not None:
        age_html = f'<div class="player-age">{age} ans</div>'
    flocage = f'<div class="player-flocage">{p["flocage"]}</div>' if pd.notna(p.get("flocage")) else ""

    has_photo = pd.notna(p.get("photo_url")) and str(p.get("photo_url")).strip()
    if has_photo:
        photo_inner = f'<img class="player-photo-img" src="{asset_href(p["photo_url"])}" alt="{p["nom"]}">{numero_bg}'
    else:
        photo_inner = f'{numero_bg}<span class="player-initials">{initials(p["nom"])}</span>'

    inner = f"""
        <div class="player-photo">{photo_inner}</div>
        <div class="player-name">{p['nom']}</div>
        {flocage}
        <div class="player-postes">{postes_html}</div>
        {age_html}
        {phrase}"""
    if linked:
        player_page_name = f"joueur-{slugify(p['nom'])}.html"
        return f'<a class="player-card" href="{page_href(player_page_name)}">{inner}</a>'
    return f'<div class="player-card">{inner}</div>'

# ---------------------------------------------------------------------------
# Page Confrontations
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Page Disponibilités
# ---------------------------------------------------------------------------

# À remplacer par l'URL du formulaire Grist une fois publié (Grist > icône Partager > Formulaire).
GRIST_FORM_URL = "https://fabienbois.getgrist.com/forms/28SnamJGooU9KTJu7vEXbX/31"

# Page "Widget disponibilités" (widget personnalisé), publiée en lecture seule
# via Grist > icône Partager > Formulaire/Page publique, avec ?embed=true.
GRIST_DISPO_WIDGET_URL = "https://fabienbois.getgrist.com/nY8Yj7GXFW8D/FC-Girafon/p/13?embed=true"

def render_disponibilites(matchs, effectif, disponibilites):
    if GRIST_FORM_URL:
        content = f'<iframe src="{GRIST_FORM_URL}" class="grist-form-frame" title="Formulaire de disponibilité"></iframe>'
    else:
        content = """
        <div class="empty-state">
          Le formulaire n'est pas encore configuré — une fois publié dans Grist
          (icône Partager → Formulaire), colle son URL dans la constante
          <code>GRIST_FORM_URL</code> en haut du script de génération.
        </div>"""

    reponses_html = f"""
    <iframe src="{GRIST_DISPO_WIDGET_URL}" class="grist-dispo-frame"
            title="Réponses de disponibilité en direct" loading="lazy"></iframe>"""

    body = f"""
    <div class="section">
      <div class="container">
        <div class="section-head"><h2>Disponibilités</h2></div>
        <p style="color:var(--grey);font-size:14px;margin-bottom:6px;">
          Indique si tu seras présent au prochain match — ça prend 10 secondes.
        </p>
        <p style="color:var(--grey);font-size:14px;margin-bottom:20px;">
          Les réponses ci-dessous s'affichent en direct, dès que quelqu'un répond.
        </p>
        {content}
        {reponses_html}
      </div>
    </div>"""
    return layout("Disponibilités", "disponibilites.html", body)


def render_confrontations(matchs, color_map):
    joues = matchs[matchs["statut"] == "Joué"].dropna(subset=["adversaire"])
    cards = []
    for adv, grp in sorted(joues.groupby("adversaire"), key=lambda kv: alpha_key(kv[0])):
        grp = grp.sort_values("date_dt", ascending=False)
        v = (grp["score_girafon"] > grp["score_adversaire"]).sum()
        d = (grp["score_girafon"] < grp["score_adversaire"]).sum()
        n = len(grp) - v - d
        bp = int(grp["score_girafon"].sum())
        bc = int(grp["score_adversaire"].sum())
        color = team_color(adv, color_map)

        rows_html = "".join(f"""
        <tr>
          <td class="confront-date">{date_fr(r['date_dt'])}</td>
          <td>{r['competition']}</td>
          <td class="num confront-score"><span class="result-letter {result_class(r)}">{ {"result-v":"V","result-n":"N","result-d":"D"}.get(result_class(r), "") }</span>{int(r['score_girafon'])} - {int(r['score_adversaire'])}</td>
        </tr>""" for _, r in grp.iterrows())

        cards.append(f"""
        <div class="confront-card">
          <div class="confront-head" style="border-left-color:{color};">
            <span class="confront-swatch" style="background:{color};"></span>
            <span class="confront-name">{adv}</span>
            <span class="confront-record">{v}V {n}N {d}D · {bp}-{bc}</span>
          </div>
          <div class="table-scroll"><table class="data">
            <tbody>{rows_html}</tbody>
          </table></div>
        </div>""")

    body = f"""
    <div class="section">
      <div class="container">
        <div class="section-head">
          <h2>Confrontations</h2>
          <span class="count">{len(cards)} adversaires rencontrés</span>
        </div>
        <div class="confront-grid">{''.join(cards) if cards else '<div class="empty-state">Aucun match joué pour le moment.</div>'}</div>
      </div>
    </div>"""
    return layout("Confrontations", "confrontations.html", body)

def render_effectif(effectif, matchs):
    cards = "".join(player_card(p) for _, p in effectif.iterrows())
    body = f"""
    <div class="section">
      <div class="container">
        <div class="section-head">
          <h2>Effectif</h2>
          <span class="count">{len(effectif)} joueurs</span>
        </div>
        <p class="hint-text">Clique sur un joueur pour voir son historique détaillé.</p>
        <div class="roster-grid">{cards}</div>
      </div>
    </div>"""
    return layout("Effectif", "effectif.html", body)

def render_player_page(p, matchs, part):
    nom = p["nom"]
    joues_ids = set(matchs_comptabilises(matchs)["id"])
    mine = part[(part["joueur"] == nom) & (part["match_id"].isin(joues_ids))]
    mine_ok = mine[mine["comptabilise"] == True]

    nb_matchs = len(mine_ok)
    nb_buts = int(mine["buts"].sum())
    nb_passes = int(mine["passes"].sum())

    history_rows = mine.merge(matchs, left_on="match_id", right_on="id").sort_values("date_dt", ascending=False)

    def match_row_html(r):
        opp = r["adversaire"]
        home_is = r["domicile_exterieur"] == "Domicile"
        hs = r["score_girafon"] if home_is else r["score_adversaire"]
        as_ = r["score_adversaire"] if home_is else r["score_girafon"]
        rclass = result_class(r)
        rlabel = RESULT_LABEL.get(rclass, "")
        result_tag = f'<span class="result-label {rclass}" style="margin-bottom:0;">{rlabel}</span>' if rlabel else ""
        stat_bits = []
        if r["buts"] > 0:
            stat_bits.append(fmt_stat_unit(r["buts"], "buts"))
        if r["passes"] > 0:
            stat_bits.append(fmt_stat_unit(r["passes"], "passes"))
        stat_txt = ", ".join(stat_bits) if stat_bits else "—"
        return f"""
        <tr>
          <td>{date_fr(r['date_dt'])}</td>
          <td>{r['competition']}</td>
          <td>vs {opp}</td>
          <td class="num">{result_tag} {int(hs)} - {int(as_)}</td>
          <td>{stat_txt}</td>
        </tr>"""

    def history_table_html(rows):
        body_rows = "".join(match_row_html(r) for _, r in rows.iterrows())
        if not body_rows:
            return '<div class="empty-state">Aucun match enregistré pour ce joueur.</div>'
        return f"""<div class="table-scroll"><table class="data">
          <thead><tr><th>Date</th><th>Compétition</th><th>Match</th><th class="num">Résultat</th><th>Perf.</th></tr></thead>
          <tbody>{body_rows}</tbody>
        </table></div>"""

    # --- Onglet Carrière : totaux + historique complet, toutes saisons ---
    carriere_html = f"""
    <div class="stat-highlight stat-highlight-3col">
      <div class="stat-big"><span class="stat-big-num">{nb_matchs}</span><span class="stat-big-label">Matchs joués</span></div>
      <div class="stat-big"><span class="stat-big-num">{nb_buts}</span><span class="stat-big-label">Buts</span></div>
      <div class="stat-big"><span class="stat-big-num">{nb_passes}</span><span class="stat-big-label">Passes D.</span></div>
    </div>
    <div class="section-head" style="margin-top:28px;"><h2>Historique des matchs</h2></div>
    {history_table_html(history_rows)}"""

    # --- Onglet Par saison : un bloc de stats + un historique par saison ---
    saisons_html = ""
    for s in sorted(history_rows["saison"].dropna().unique().tolist(),
                     key=lambda x: int(x.split("/")[0].strip()), reverse=True):
        rows_s = history_rows[history_rows["saison"] == s]
        ids_s = set(rows_s["id"])
        mine_ok_s = mine_ok[mine_ok["match_id"].isin(ids_s)]
        buts_s = int(mine[mine["match_id"].isin(ids_s)]["buts"].sum())
        passes_s = int(mine[mine["match_id"].isin(ids_s)]["passes"].sum())
        saisons_html += f"""
        <div class="section-head" style="margin-top:28px;"><h3 style="font-family:var(--font-display);font-size:16px;">Saison {s}</h3></div>
        <div class="stat-highlight stat-highlight-3col" style="margin-bottom:16px;">
          <div class="stat-big"><span class="stat-big-num">{len(mine_ok_s)}</span><span class="stat-big-label">Matchs joués</span></div>
          <div class="stat-big"><span class="stat-big-num">{buts_s}</span><span class="stat-big-label">Buts</span></div>
          <div class="stat-big"><span class="stat-big-num">{passes_s}</span><span class="stat-big-label">Passes D.</span></div>
        </div>
        {history_table_html(rows_s)}"""
    if not saisons_html:
        saisons_html = '<div class="empty-state">Aucun match enregistré pour ce joueur.</div>'

    card_html = player_card(p, linked=False, show_phrase=True)

    body = f"""
    <div class="section">
      <div class="container">
        <a href="{page_href('effectif.html')}" class="count">&larr; Retour à l'effectif</a>
        <div class="player-page-grid" style="margin-top:16px;">
          <div class="player-page-col">{card_html}</div>
          <div class="player-page-col">
            <div class="subtabs">
              <button class="active" onclick="showSub('carriere')">Carrière</button>
              <button onclick="showSub('parsaison')">Par saison</button>
            </div>
            <div id="carriere" class="subpanel active">{carriere_html}</div>
            <div id="parsaison" class="subpanel">{saisons_html}</div>
          </div>
        </div>
      </div>
    </div>
    <script>
    function showSub(id){{
      document.querySelectorAll('.subpanel').forEach(p => p.classList.remove('active'));
      document.querySelectorAll('.subtabs button').forEach(b => b.classList.remove('active'));
      document.getElementById(id).classList.add('active');
      event.target.classList.add('active');
    }}
    </script>"""
    return layout(nom, "effectif.html", body)

# ---------------------------------------------------------------------------
# Page Statistiques
# ---------------------------------------------------------------------------

def compute_collectives(matchs):
    joues = matchs_comptabilises(matchs)

    def stats(df):
        n = len(df)
        v = (df["score_girafon"] > df["score_adversaire"]).sum()
        d = (df["score_girafon"] < df["score_adversaire"]).sum()
        nul = n - v - d
        bp = df["score_girafon"].sum()
        bc = df["score_adversaire"].sum()
        return dict(matchs=n, v=v, n=nul, d=d,
                    pct=round(v/n*100) if n else 0,
                    pctn=round(nul/n*100) if n else 0,
                    pctd=round(d/n*100) if n else 0,
                    bp=int(bp), bc=int(bc), diff=int(bp-bc),
                    diffm=round((bp-bc)/n,2) if n else 0,
                    bpm=round(bp/n,1) if n else 0,
                    bcm=round(bc/n,1) if n else 0)

    groups = [
        ("Total", joues),
        ("Championnat", joues[joues["competition"].str.startswith("Championnat", na=False)]),
        ("Coupe", joues[joues["competition"].str.startswith("Coupe", na=False)]),
    ]
    championnats_reels = sorted(
        joues[joues["competition"].str.startswith("Championnat", na=False)]["competition"].dropna().unique().tolist()
    )
    for comp in championnats_reels:
        groups.append((f"— {comp}", joues[joues["competition"] == comp]))
    return [(label, stats(df)) for label, df in groups]

def compute_individuelles(matchs, part, effectif):
    joues_ids = set(matchs_comptabilises(matchs)["id"])
    p = part[part["match_id"].isin(joues_ids)].copy()
    p_ok = p[p["comptabilise"] == True]

    matchs_joues = p_ok[p_ok["joueur"].notna()].groupby("joueur").size()
    buts = p.groupby("joueur")["buts"].sum()
    passes = p.groupby("joueur")["passes"].sum()

    noms = effectif["nom"].tolist()
    data = []
    for nom in noms:
        data.append(dict(
            nom=nom,
            matchs=int(matchs_joues.get(nom, 0)),
            buts=int(buts.get(nom, 0)),
            passes=int(passes.get(nom, 0)),
        ))
    return data

def leaderboard(data, key, label, accent, numero_map):
    """Classement façon site pro : barres proportionnelles, numéro de maillot en avatar, égalités gérées, top 3 mis en valeur."""
    rows = sorted(data, key=lambda d: -d[key])
    ranks = dense_ranks(rows, key)
    maxval = max((r[key] for r in rows), default=0) or 1
    items = []
    for r, rank in zip(rows, ranks):
        top_cls = f"top-{rank}" if rank <= 3 else ""
        items.append(f"""
        <div class="lb-row {top_cls}">
          <div class="lb-rank">{medal_html(rank)}</div>
          <div class="lb-avatar">{avatar_label(r['nom'], numero_map)}</div>
          <div class="lb-name">{r['nom']}</div>
          <div class="lb-bar-track"><div class="lb-bar {accent}-bar" style="width:{round(r[key]/maxval*100)}%"></div></div>
          <div class="lb-value">{r[key]}</div>
        </div>""")
    return f"""
    <div class="leaderboard">
      <div class="leaderboard-head {accent}-head">{label}</div>
      <div class="leaderboard-body">{''.join(items)}</div>
    </div>"""

def competition_card(label, s):
    return f"""
    <div class="comp-card">
      <div class="comp-card-head">{label}</div>
      <div class="comp-card-record">{s['v']}<span>V</span> {s['n']}<span>N</span> {s['d']}<span>D</span></div>
      <div class="comp-card-grid">
        <div><span class="cc-num">{s['matchs']}</span><span class="cc-label">Matchs</span></div>
        <div><span class="cc-num">{s['pct']}%</span><span class="cc-label">%V</span></div>
        <div><span class="cc-num">{s['pctd']}%</span><span class="cc-label">%D</span></div>
        <div><span class="cc-num">{'+' if s['diff']>=0 else ''}{s['diff']}</span><span class="cc-label">Diff.</span></div>
        <div><span class="cc-num">{s['bp']}</span><span class="cc-label">Buts +</span></div>
        <div><span class="cc-num">{s['bc']}</span><span class="cc-label">Buts −</span></div>
        <div><span class="cc-num">{s['bpm']}</span><span class="cc-label">Buts +/m</span></div>
        <div><span class="cc-num">{s['bcm']}</span><span class="cc-label">Buts −/m</span></div>
      </div>
    </div>"""

def render_statistiques(matchs, part, effectif):
    coll = dict(compute_collectives(matchs))
    numero_map = build_numero_map(effectif)

    t = coll["Total"]
    highlight = f"""
    <div class="stat-hero">
      <span class="stat-hero-num">{t['matchs']}</span>
      <span class="stat-hero-label">Matchs joués</span>
    </div>
    <div class="stat-highlight">
      <div class="stat-big"><span class="stat-big-num">{t['v']}</span><span class="stat-big-label">Victoires</span><span class="stat-big-sub">{t['pct']}%</span></div>
      <div class="stat-big"><span class="stat-big-num">{t['n']}</span><span class="stat-big-label">Nuls</span><span class="stat-big-sub">{t['pctn']}%</span></div>
      <div class="stat-big"><span class="stat-big-num">{t['d']}</span><span class="stat-big-label">Défaites</span><span class="stat-big-sub">{t['pctd']}%</span></div>
      <div class="stat-big"><span class="stat-big-num">{'+' if t['diff']>=0 else ''}{t['diff']}</span><span class="stat-big-label">Différence de buts</span></div>
      <div class="stat-big"><span class="stat-big-num">{t['bp']}</span><span class="stat-big-label">Buts marqués</span><span class="stat-big-sub">{t['bpm']}/match</span></div>
      <div class="stat-big"><span class="stat-big-num">{t['bc']}</span><span class="stat-big-label">Buts encaissés</span><span class="stat-big-sub">{t['bcm']}/match</span></div>
    </div>"""

    comp_cards = "".join(
        competition_card(label, s) for label, s in coll.items() if label != "Total"
    )

    indiv = compute_individuelles(matchs, part, effectif)

    podium_buts = podium_visual_html(indiv, "buts", "buts", numero_map)
    podium_passes = podium_visual_html(indiv, "passes", "passes", numero_map)

    podium_section = ""
    if podium_buts or podium_passes:
        podium_section = '<div class="stat-cols-2" style="margin-bottom:20px;">'
        if podium_buts:
            podium_section += f'<div><h3 class="podium-title">Top buteurs</h3>{podium_buts}</div>'
        if podium_passes:
            podium_section += f'<div><h3 class="podium-title">Top passeurs</h3>{podium_passes}</div>'
        podium_section += '</div>'

    body = f"""
    <div class="section">
      <div class="container">
        {highlight}

        <div class="section-head" style="margin-top:8px;"><h2>Par compétition</h2></div>
        <div class="comp-card-grid-outer">{comp_cards}</div>

        <div class="section-head" style="margin-top:36px;"><h2>Statistiques individuelles</h2></div>

        {podium_section}

        <div class="stat-cols">
          {leaderboard(indiv, 'matchs', 'Matchs joués', 'mj', numero_map)}
          {leaderboard(indiv, 'buts', 'Buteurs', 'buts', numero_map)}
          {leaderboard(indiv, 'passes', 'Passeurs', 'passes', numero_map)}
        </div>
      </div>
    </div>"""
    return layout("Statistiques", "statistiques.html", body)

# ---------------------------------------------------------------------------
# Génération
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Génération
# ---------------------------------------------------------------------------

def generate_season_pages(matchs_all, part, effectif, classement_all, annonces, color_map, stade_map):
    """Génère les 6 pages 'saison' pour la saison actuellement pointée par SEASON/_CTX,
    dans le bon dossier (racine pour la saison courante, sous-dossier sinon)."""
    matchs = matchs_all[matchs_all["saison"] == SEASON].reset_index(drop=True)
    classement = classement_all[classement_all["saison"] == SEASON].reset_index(drop=True)

    pages = {
        "index.html": render_index(matchs, part, annonces, effectif, color_map, stade_map),
        "calendrier.html": render_calendrier(matchs, part, effectif, color_map, stade_map),
        "championnat.html": render_championnat(matchs, classement, part, effectif, color_map, stade_map),
        "coupe.html": render_coupe(matchs, part, effectif, color_map, stade_map),
        "statistiques.html": render_statistiques(matchs, part, effectif),
    }

    folder = OUT / _CTX["season_path"] if _CTX["season_path"] else OUT
    folder.mkdir(parents=True, exist_ok=True)
    for name, html in pages.items():
        (folder / name).write_text(html, encoding="utf-8")
    return len(pages)

def main():
    global SEASON, SEASONS, CURRENT_SEASON
    matchs_all, part, effectif, classement_all, annonces, club_info, adversaires, liens_utiles, stades, disponibilites = load()

    SEASONS = compute_seasons(matchs_all)
    CURRENT_SEASON = SEASONS[0]
    color_map = build_color_map(adversaires)
    stade_map = build_stade_map(stades)

    # Le bandeau sticky et les liens de pied de page reflètent toujours la saison
    # courante, sur TOUTES les pages, y compris quand on navigue dans une archive
    matchs_current = matchs_all[matchs_all["saison"] == CURRENT_SEASON].reset_index(drop=True)
    _STICKY_HTML["value"] = build_sticky(matchs_current)
    _LIENS_HTML["value"] = build_liens_footer(liens_utiles)

    OUT.mkdir(parents=True, exist_ok=True)
    total_pages = 0

    # Une passe par saison : la plus récente à la racine, les autres archivées
    # dans un sous-dossier (ex. 2025-2026/) — voir SITE_BASE / season_slug()
    for s in SEASONS:
        SEASON = s
        _CTX["season_path"] = "" if s == CURRENT_SEASON else season_slug(s) + "/"
        total_pages += generate_season_pages(matchs_all, part, effectif, classement_all,
                                              annonces, color_map, stade_map)

    # Pages hors saison : une seule version, toujours à la racine, reflète
    # l'effectif et les informations actuelles du club (pas d'archive par saison)
    SEASON = CURRENT_SEASON
    _CTX["season_path"] = ""
    (OUT / "club.html").write_text(render_club(club_info, stades), encoding="utf-8")
    (OUT / "disponibilites.html").write_text(
        render_disponibilites(matchs_current, effectif, disponibilites), encoding="utf-8")
    (OUT / "effectif.html").write_text(render_effectif(effectif, matchs_current), encoding="utf-8")
    (OUT / "confrontations.html").write_text(
        render_confrontations(matchs_all, color_map), encoding="utf-8")
    for _, p in effectif.iterrows():
        (OUT / f"joueur-{slugify(p['nom'])}.html").write_text(
            render_player_page(p, matchs_all, part), encoding="utf-8")
    total_pages += 4 + len(effectif)

    print(f"Site généré : {total_pages} pages sur {len(SEASONS)} saison(s) — {SEASONS}")

if __name__ == "__main__":
    main()
