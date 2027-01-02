"""Teams the pickers know about. Flags are simple drawings; club icons are plain shirts in team colours,
never crests (those are trademarks; admin may upload one they have permission to use)."""
import re

KITS = ["Home", "Away", "Third", "Retro"]
CONTINENTS = ["Africa", "Europe", "South America", "North America", "Asia", "Other"]
LEAGUES = ["La Liga", "Premier League", "Serie A", "Bundesliga", "Ligue 1", "MLS", "Saudi Pro League", "Other"]


# lettering a shopper can pick: key -> (label, font family). Free fonts, not any club's own.
FONTS = {"classic": ("Classic", "Bebas Neue"), "bold": ("Bold", "Oswald"),
         "block": ("Block", "Graduate"), "modern": ("Modern", "Teko")}


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "team"


def league_key(name: str) -> str:
    """Where a league's uploaded logo is filed, apart from team badges."""
    return "league-" + slug(name)


def _svg(body):
    return f'<svg viewBox="0 0 60 60" preserveAspectRatio="xMidYMid slice" aria-hidden="true">{body}</svg>'


def _rows(*colours):
    h = 60 / len(colours)
    return _svg("".join(f'<rect y="{i * h:g}" width="60" height="{h:g}" fill="{c}"/>' for i, c in enumerate(colours)))


def _cols(*colours):
    w = 60 / len(colours)
    return _svg("".join(f'<rect x="{i * w:g}" width="{w:g}" height="60" fill="{c}"/>' for i, c in enumerate(colours)))


def _star(colour, size=22, y=38):
    return f'<text x="30" y="{y}" font-size="{size}" text-anchor="middle" fill="{colour}">★</text>'


def _with(flag, extra):
    return flag.replace("</svg>", extra + "</svg>")


FLAGS = {
    "Nigeria": _cols("#008751", "#fff", "#008751"),
    "Ghana": _with(_rows("#ce1126", "#fcd116", "#006b3f"), _star("#000")),
    "Senegal": _with(_cols("#00853f", "#fdef42", "#e31b23"), _star("#00853f", 18, 36)),
    "Cameroon": _with(_cols("#007a5e", "#ce1126", "#fcd116"), _star("#fcd116", 18, 36)),
    "Ivory Coast": _cols("#f77f00", "#fff", "#009e60"),
    "Morocco": _with(_rows("#c1272d"), _star("#006233", 30, 41)),
    "Egypt": _rows("#ce1126", "#fff", "#000"),
    "Algeria": _with(_cols("#006233", "#fff"), '<path d="M37 19a13 13 0 1 0 0 22 11 11 0 1 1 0-22z" fill="#d21034"/>' + _star("#d21034", 14, 35)),
    "England": _svg('<rect width="60" height="60" fill="#fff"/><path d="M25 0h10v25h25v10H35v25H25V35H0V25h25z" fill="#ce1124"/>'),
    "France": _cols("#0055a4", "#fff", "#ef4135"),
    "Spain": _svg('<rect width="60" height="60" fill="#aa151b"/><rect y="15" width="60" height="30" fill="#f1bf00"/>'),
    "Portugal": _svg('<rect width="60" height="60" fill="#da291c"/><rect width="24" height="60" fill="#046a38"/><circle cx="24" cy="30" r="9" fill="#ffe900"/><circle cx="24" cy="30" r="5" fill="#da291c"/>'),
    "Germany": _rows("#000", "#dd0000", "#ffce00"),
    "Italy": _cols("#009246", "#fff", "#ce2b37"),
    "Netherlands": _rows("#ae1c28", "#fff", "#21468b"),
    "Belgium": _cols("#000", "#fae042", "#ed2939"),
    "Croatia": _with(_rows("#ff0000", "#fff", "#171796"), "".join(
        f'<rect x="{21 + x * 6}" y="{18 + y * 6}" width="6" height="6" fill="{"#ff0000" if (x + y) % 2 == 0 else "#fff"}"/>'
        for x in range(3) for y in range(4))),
    "Argentina": _with(_rows("#74acdf", "#fff", "#74acdf"), '<circle cx="30" cy="30" r="6" fill="#f6b40e"/>'),
    "Brazil": _svg('<rect width="60" height="60" fill="#009b3a"/><path d="M30 8 56 30 30 52 4 30z" fill="#fedf00"/><circle cx="30" cy="30" r="11" fill="#002776"/>'),
    "Colombia": _svg('<rect width="60" height="60" fill="#fcd116"/><rect y="30" width="60" height="15" fill="#003893"/><rect y="45" width="60" height="15" fill="#ce1126"/>'),
    "Uruguay": _with(_rows("#fff", "#0038a8", "#fff", "#0038a8", "#fff", "#0038a8", "#fff", "#0038a8", "#fff"),
                     '<rect width="30" height="33" fill="#fff"/><circle cx="15" cy="17" r="8" fill="#fcd116"/>'),
    "Mexico": _with(_cols("#006847", "#fff", "#ce1126"), '<circle cx="30" cy="30" r="6" fill="#8c5a2b"/>'),
    "USA": _with(_rows(*["#b22234", "#fff"] * 4, "#b22234"), '<rect width="32" height="33" fill="#3c3b6e"/>' + _star("#fff", 18, 23).replace('x="30"', 'x="16"')),
    "Japan": _svg('<rect width="60" height="60" fill="#fff"/><circle cx="30" cy="30" r="14" fill="#bc002d"/>'),
}

_COUNTRIES = {
    "Africa": ("CAF • African Nations", ["Nigeria", "Ghana", "Senegal", "Morocco", "Cameroon", "Ivory Coast", "Egypt", "Algeria"]),
    "Europe": ("UEFA • European Nations", ["England", "France", "Spain", "Portugal", "Germany", "Italy", "Netherlands", "Belgium", "Croatia"]),
    "South America": ("CONMEBOL • South American Nations", ["Argentina", "Brazil", "Colombia", "Uruguay"]),
    "North America": ("Concacaf • North American Nations", ["USA", "Mexico"]),
    "Asia": ("AFC • Asian Nations", ["Japan"]),
}

# name: (league, city, main colour, second colour)
_CLUBS = {
    "Real Madrid": ("La Liga", "Madrid, Spain", "#f4f4f4", "#00529f"),
    "Barcelona": ("La Liga", "Barcelona, Spain", "#a50044", "#edbb00"),
    "Atletico Madrid": ("La Liga", "Madrid, Spain", "#cb3524", "#fff"),
    "Arsenal": ("Premier League", "London, England", "#db0007", "#fff"),
    "Aston Villa": ("Premier League", "Birmingham, England", "#670e36", "#95bfe5"),
    "Chelsea": ("Premier League", "London, England", "#034694", "#fff"),
    "Liverpool": ("Premier League", "Liverpool, England", "#c8102e", "#fff"),
    "Manchester City": ("Premier League", "Manchester, England", "#6cabdd", "#1c2c5b"),
    "Manchester United": ("Premier League", "Manchester, England", "#da291c", "#fbe122"),
    "Tottenham": ("Premier League", "London, England", "#132257", "#fff"),
    "Newcastle": ("Premier League", "Newcastle, England", "#241f20", "#fff"),
    "AC Milan": ("Serie A", "Milan, Italy", "#fb090b", "#000"),
    "Inter Milan": ("Serie A", "Milan, Italy", "#0068a8", "#000"),
    "Juventus": ("Serie A", "Turin, Italy", "#111", "#fff"),
    "Napoli": ("Serie A", "Naples, Italy", "#12a0d7", "#fff"),
    "Roma": ("Serie A", "Rome, Italy", "#8e1f2f", "#f0bc42"),
    "Bayern Munich": ("Bundesliga", "Munich, Germany", "#dc052d", "#fff"),
    "Borussia Dortmund": ("Bundesliga", "Dortmund, Germany", "#fde100", "#000"),
    "Paris Saint-Germain": ("Ligue 1", "Paris, France", "#004170", "#da291c"),
    "Marseille": ("Ligue 1", "Marseille, France", "#2faee0", "#fff"),
    "Inter Miami": ("MLS", "Miami, USA", "#f7b5cd", "#000"),
    "Al Nassr": ("Saudi Pro League", "Riyadh, Saudi Arabia", "#ffe100", "#003b7a"),
}

COUNTRIES = {name: (continent, subtitle) for continent, (subtitle, names) in _COUNTRIES.items() for name in names}
CLUBS = _CLUBS
_KNOWN = {name.lower(): name for name in [*COUNTRIES, *CLUBS]}


def canonical(team: str) -> str:
    """'arsenal' and 'ARSENAL' are Arsenal."""
    return _KNOWN.get(team.strip().lower(), team.strip())


def find_in(text: str) -> str:
    """The known team named inside a product name, if any."""
    low = text.lower()
    return next((n for n in sorted(_KNOWN.values(), key=len, reverse=True)
                 if re.search(rf"\b{re.escape(n.lower())}\b", low)), "")


# club: (body, sleeves, stripes or "", collar)
SHIRTS = {
    "Real Madrid": ("#f4f4f4", "#f4f4f4", "", "#00529f"), "Barcelona": ("#004d98", "#004d98", "#a50044", "#edbb00"),
    "Atletico Madrid": ("#f4f4f4", "#cb3524", "#cb3524", "#1d2f6f"), "Arsenal": ("#db0007", "#ffffff", "", "#ffffff"),
    "Aston Villa": ("#670e36", "#95bfe5", "", "#95bfe5"), "Chelsea": ("#034694", "#034694", "", "#ffffff"),
    "Liverpool": ("#c8102e", "#c8102e", "", "#ffffff"), "Manchester City": ("#6cabdd", "#6cabdd", "", "#ffffff"),
    "Manchester United": ("#da291c", "#da291c", "", "#111111"), "Tottenham": ("#f4f4f4", "#f4f4f4", "", "#132257"),
    "Newcastle": ("#f4f4f4", "#111111", "#111111", "#111111"), "AC Milan": ("#111111", "#111111", "#fb090b", "#ffffff"),
    "Inter Milan": ("#111111", "#111111", "#0068a8", "#ffffff"), "Juventus": ("#f4f4f4", "#111111", "#111111", "#111111"),
    "Napoli": ("#12a0d7", "#12a0d7", "", "#ffffff"), "Roma": ("#8e1f2f", "#8e1f2f", "", "#f0bc42"),
    "Bayern Munich": ("#dc052d", "#dc052d", "", "#ffffff"), "Borussia Dortmund": ("#fde100", "#111111", "", "#111111"),
    "Paris Saint-Germain": ("#004170", "#004170", "", "#da291c"), "Marseille": ("#f4f4f4", "#f4f4f4", "", "#2faee0"),
    "Inter Miami": ("#f7b5cd", "#f7b5cd", "", "#111111"), "Al Nassr": ("#ffe100", "#003b7a", "", "#003b7a"),
}


def shirt(body: str, sleeves: str, stripes: str = "", collar: str = "#fff", neck: str = "v") -> str:
    """A short-sleeved football shirt. neck="" draws the back."""
    torso = "M33 9C39 15 61 15 67 9L74 12V91Q50 96 26 91V12Z"
    left = "M33 9 19 14 3 36 18 47 27 35 26 12Z"
    right = "M67 9 81 14 97 36 82 47 73 35 74 12Z"
    bars = "".join(f'<rect x="{x}" y="14" width="8" height="78" fill="{stripes}"/>' for x in (31, 46, 61)) if stripes else ""
    front = f'<path d="M37 11 50 24 63 11" fill="none" stroke="{collar}" stroke-width="4" stroke-linejoin="round"/>' if neck else ""
    return ('<svg viewBox="0 0 100 100" aria-hidden="true">'
            f'<path d="{torso}" fill="{body}"/>{bars}<path d="{left}" fill="{sleeves}"/><path d="{right}" fill="{sleeves}"/>'
            '<path d="M26 35V91Q31 92 35 93V26ZM74 35V91Q69 92 65 93V26Z" fill="#000" opacity=".13"/>'
            f'<path d="M5.5 33 20.500 44M94.500 33 79.500 44" stroke="{collar}" stroke-width="3"/>'
            f'<path d="M33 9C39 15 61 15 67 9" fill="none" stroke="{collar}" stroke-width="3.500"/>{front}'
            '<path d="M33 9 19 14 3 36 18 47 26 36V91Q50 96 74 91V36L82 47 97 36 81 14 67 9C61 15 39 15 33 9Z" '
            'fill="none" stroke="#8a8a8a" stroke-width="1" stroke-linejoin="round"/></svg>')


def back_of(team: str) -> str:
    return shirt(*SHIRTS.get(team, ("#2b2b2b", "#1a1a1a", "", "#d6b94b")), neck="")


LEAGUE_FLAGS = {"La Liga": "Spain", "Premier League": "England", "Serie A": "Italy",
                "Bundesliga": "Germany", "Ligue 1": "France", "MLS": "USA"}


def describe(team: str, category: str, league: str = "") -> dict:
    team = canonical(team)
    d = {"name": team, "slug": slug(team), "flag": "", "colours": ("#262626", "#d6b94b"),
         "initials": "".join(w[0] for w in re.split(r"[\s-]+", team) if w)[:3].upper()}
    if category == "national":
        group, subtitle = COUNTRIES.get(team, ("Other", "National team"))
        d.update(group=group, subtitle=subtitle, flag=FLAGS.get(team, ""))
    else:
        known = CLUBS.get(team)
        d.update(group=known[0] if known else (league or "Other"), subtitle=known[1] if known else (league or "Club"),
                 kit=shirt(*SHIRTS.get(team, ("#444444", "#222222", "", "#d6b94b"))))
        if known:
            d["colours"] = known[2:]
    return d
