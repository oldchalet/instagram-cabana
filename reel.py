"""v24 -> v25: poze originale, format unic pe clip, treceri line."""
import re
from pathlib import Path
F = Path(__file__).resolve().parent.parent / "repo/reel.py"
t = F.read_text(encoding="utf-8")

def u(a, b):
    global t
    assert t.count(a) == 1, (t.count(a), a[:90])
    t = t.replace(a, b)

def intre(start, stop, nou):
    """Înlocuiește tot de la start (inclus) până la stop (exclus)."""
    global t
    assert t.count(start) == 1 and t.count(stop) >= 1, (start, stop)
    a = t.index(start); b = t.index(stop, a)
    t = t[:a] + nou + t[b:]

u("""  - pozele și clipurile rămân în FORMATUL LOR ORIGINAL: nimic nu se mărește și nu se taie;
    dacă nu umplu ecranul, spațiul rămas se umple cu o copie estompată a lor
""", """  - pozele și clipurile rămân ORIGINALE: nu se măresc, nu se taie, nu li se schimbă culorile sau contrastul;
    dacă nu umplu ecranul, în jur rămâne negru simplu, la fel pe tot clipul
  - toate cadrele unui clip au ACELAȘI format (doar 3:4, doar 9:16 etc.), ca trecerea dintre ele să nu se simtă
""")
u("""  - tăieturi sec și „swipe”-uri scurte, uneori deschidere tip colaj (3 poze una sub alta)
""", """  - treceri line, lungi, dintr-un cadru în altul (fără tăieturi sec, „swipe”-uri sau colaje)
""")
u('SECUNDE_BAZA = {"instagram": 2.4, "tiktok": 1.9} ', 'TRECERE = 0.8                     # secunde: cât durează trecerea lină dintre două cadre\n'
  'LATIME_MINIMA = 1000              # pozele mai mici (de exemplu primite pe WhatsApp) ies neclare; se evită\n'
  'SECUNDE_BAZA = {"instagram": 3.0, "tiktok": 2.6} ')
intre('TRANZITII = ["taieturi"', "STILURI_TEXT = {", 'TRANZITII = ["fin"]                                  # o singură trecere, lină, peste tot\n\n')
u('        "tranzitii": {"taieturi": 2, "swipe": 3, "mix": 3},\n', '        "tranzitii": {"fin": 1},\n')
u('        "culoare": alege(CULORI, evitate("culoare")),\n', "")
u('        "colaj": random.random() < 0.3,\n', "")

# alegerea cadrelor: ordine cu treceri blânde de lumină
u('"Fără cadre aproape identice. Dacă există clipuri video potrivite temei, include cel puțin unul.\\n"',
  '"Fără cadre aproape identice.\\n"')
u('"PASUL 4 – ORDINEA: celelalte cadre într-o ordine firească, ca o plimbare sau ca trecerea timpului.\\n"',
  '"PASUL 4 – ORDINEA: celelalte cadre într-o ordine firească, ca o plimbare sau ca trecerea timpului. "\n'
  '        "Cadrele curg lin unul în altul, deci pune alăturate cadrele cu lumină și culori apropiate "\n'
  '        "(nu trece direct de la unul foarte luminos la unul întunecat).\\n"')

# încadrare fără nicio copie mărită
intre("# clip care nu are exact formatul ecranului", "FILTRU_ORIZONTAL = FILTRU_INTREG",
'''# clip care nu are exact formatul ecranului (9:16): apare ÎNTREG, nemărit și netăiat, pe negru simplu
FILTRU_INTREG = (f"scale={W}:{H}:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos,"
                 f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black")
''')
intre("def video_ecran_intreg(cale: Path) -> bool:", "# culori video standard",
'''def dimensiuni_video(cale: Path):
    """(lățime, înălțime) așa cum se vede clipul pe telefon, ținând cont de rotire; (0, 0) dacă nu se poate citi."""
    r_ = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=width,height:stream_tags=rotate:stream_side_data=rotation", "-of", "json", str(cale)],
        capture_output=True, text=True)
    try:
        st = (json.loads(r_.stdout).get("streams") or [{}])[0]
        w, h = int(st.get("width", 0)), int(st.get("height", 0))
        rot = st.get("tags", {}).get("rotate")
        for sd in st.get("side_data_list", []) or []:
            if "rotation" in sd:
                rot = sd["rotation"]
        if rot is not None and abs(int(float(rot))) % 180 == 90:
            w, h = h, w
        return w, h
    except (ValueError, TypeError):
        return 0, 0


FORMATE = {"9:16": 9 / 16, "2:3": 2 / 3, "3:4": 3 / 4, "4:5": 4 / 5, "1:1": 1.0, "5:4": 5 / 4, "4:3": 4 / 3,
           "3:2": 3 / 2, "16:9": 16 / 9}


def formatul(w, h):
    """Formatul cel mai apropiat. Panoramele și formatele neobișnuite sunt „altul”."""
    if not w or not h:
        return "altul"
    nume = min(FORMATE, key=lambda k: abs(math.log(w / h / FORMATE[k])))
    return nume if abs(math.log(w / h / FORMATE[nume])) < 0.035 else "altul"


def formate_folosibile(candidati, minim):
    """Formatele care au destule cadre pentru un clip întreg."""
    nr = {}
    for c in candidati:
        nr[c["format"]] = nr.get(c["format"], 0) + 1
    return {f: n for f, n in nr.items() if f != "altul" and n >= minim}


def acelasi_format(candidati):
    """Păstrează doar cadre cu același format, ca imaginea să nu își schimbe mărimea în timpul clipului.
    Alternează formatele de la un clip la altul, când are de unde alege."""
    clare = [c for c in candidati if not c.get("mica")]
    for lista, minim in ((clare, MAX_CADRE), (clare, MIN_CADRE), (candidati, MIN_CADRE)):
        nr = formate_folosibile(lista, minim)
        if nr:
            ultimul = [(r.get("instagram") or {}).get("format") for r in stiluri_recente()[-1:]]
            ales = alege(nr, evitate=ultimul, ponderi=nr)
            log(f"Formatul clipului: {ales} ({nr[ales]} cadre potrivite)")
            return [c for c in lista if c["format"] == ales], ales
    log("! Nu sunt destule cadre cu același format; le folosesc pe cele disponibile.")
    return candidati, "amestecat"


''')

intre("def pregateste_poza(sursa: Path, dest: Path) -> Path:", "def cel_mai_bun_moment(",
'''def in_srgb(img):
    """Pozele de iPhone au culori „Display P3”. Convertite corect, arată în clip ca în telefon."""
    icc = img.info.get("icc_profile")
    if icc:
        try:
            import io
            from PIL import ImageCms
            return ImageCms.profileToProfile(img, ImageCms.ImageCmsProfile(io.BytesIO(icc)),
                                             ImageCms.createProfile("sRGB"), outputMode="RGB")
        except (ImageCms.PyCMSError, OSError, ValueError):
            pass
    return img.convert("RGB")


def pregateste_poza(sursa: Path, dest: Path) -> Path:
    """Poza originală, întreagă: nu se taie, nu se mărește și nu i se schimbă culorile sau contrastul.
    E doar micșorată cât să încapă pe ecran; în jurul ei rămâne negru simplu."""
    img = in_srgb(ImageOps.exif_transpose(Image.open(sursa)))
    scara = min(W / img.width, H / img.height, 1.0)
    if scara < 1:
        img = img.resize((round(img.width * scara), round(img.height * scara)), Image.LANCZOS)
    ecran = Image.new("RGB", (W, H), (0, 0, 0))
    ecran.paste(img, ((W - img.width) // 2, (H - img.height) // 2))
    ecran.save(dest, "JPEG", quality=98, subsampling=0)
    return dest


''')

# tranziții
intre("def plan_tranzitii(n, familie, durate):", "def randeaza_segment(",
'''def plan_tranzitii(n, durate):
    """Aceeași trecere lină între toate cadrele: (tip, secunde)."""
    return [("fade", round(min(TRECERE, min(durate[i], durate[i + 1]) * 0.35), 3)) for i in range(n - 1)]


''')
intre("def colaj(cadre, dest: Path) -> Path:", "# ---------------------------------------------------------------- text\n", "")
intre("    # deschidere tip colaj (3 poze una sub alta), apoi cadrele pe rând", '    if reteta["final"] == "card":', "")
u('tranzitii = plan_tranzitii(n, reteta["tranzitii"], durate)\n    if reteta["final"] == "card":\n        tranzitii[-1] = ("fadeblack", 0.4)\n',
  "tranzitii = plan_tranzitii(n, durate)\n")
u("{CULORI[reteta['culoare']]},fade=t=out", "fade=t=out")
u("        df = 0.15\n", "        df = 0.35\n")
u("a = 0.12 if i0 == 0", "a = 0.05 if i0 == 0")
u('    img = Image.open(ultimul_cadru).convert("RGB").filter(ImageFilter.GaussianBlur(22))\n'
  '    img = Image.blend(img, Image.new("RGB", img.size, (0, 0, 0)), 0.55)\n',
  '    img = Image.new("RGB", (W, H), (0, 0, 0))      # negru simplu, fără copia mărită a ultimei poze\n')
u("card_final(cadre[-1][\"cadru\"], ", "card_final(")
u("def card_final(ultimul_cadru: Path, nume_stil", "def card_final(nume_stil")

# pregătirea candidaților
u("            intreg = video_ecran_intreg(src)\n", "            w, h = dimensiuni_video(src)\n            intreg = h > 0 and abs(w / h - W / H) < 0.02\n")
u('"ecran_intreg": intreg, "moment": moment})', '"ecran_intreg": intreg, "moment": moment,\n'
  '                        "format": formatul(w, h), "mica": min(w, h) < LATIME_MINIMA})')
u('''            rez.append({"f": f, "tip": "poza", "cadru": c, "original": src})
''', '''            with Image.open(src) as im:
                w, h = ImageOps.exif_transpose(im).size
            rez.append({"f": f, "tip": "poza", "cadru": c, "original": src,
                        "format": formatul(w, h), "mica": min(w, h) < LATIME_MINIMA})
''')
u("def pregateste_candidati(candidati_drive, drive):\n    rez = []\n    for i, f in enumerate(candidati_drive):",
  "def pregateste_candidati(candidati_drive, drive, de_la=0):\n    rez = []\n    for i, f in enumerate(candidati_drive, de_la):")
u("    candidati = pregateste_candidati(esantion(media), drive)\n",
'''    primii = esantion(media)
    candidati = pregateste_candidati(primii, drive)
    if not formate_folosibile([c for c in candidati if not c["mica"]], MAX_CADRE):
        id_uri = {f["id"] for f in primii}         # mai caut, ca să am destule cadre cu același format
        rest = [f for f in media if f["id"] not in id_uri]
        if rest:
            candidati += pregateste_candidati(esantion(rest), drive, de_la=len(primii))
''')
u("    reteta_ig = pune_trend(alege_reteta(\"instagram\"), trenduri)\n",
  "    reteta_ig = pune_trend(alege_reteta(\"instagram\"), trenduri)\n    candidati, reteta_ig[\"format\"] = acelasi_format(candidati)\n")
F.write_text(t, encoding="utf-8", newline="\n")
print("gata", len(t.splitlines()), "rânduri; rămase:", re.findall(r"CULORI\[|colaj\(|autocontrast|gblur|FILTRU_ORIZONTAL", t))

# fapte: fără facilități care nu sunt în setari.json (de exemplu sauna) și fără detalii false din exemplele de trend
u('        "Fii concret: un moment pe care', '        "Nu pomeni facilități care nu apar în informațiile de mai sus, chiar dacă par să se vadă în imagini "\n'
  '        "(de exemplu saună sau ciubăr). Exemplul de format e doar un model: nu prelua din el munte, zăpadă sau altceva neadevărat.",\n'
  '        "Fii concret: un moment pe care')
u('    jos = [c.lower() for c in CLISEE_INTERZISE]\n', '    jos = cuvinte_interzise()\n')
u('for c in CLISEE_INTERZISE for t in texte)', 'for c in cuvinte_interzise() for t in texte)')
u('def citeste_variante(raspuns, k):', 'def cuvinte_interzise():\n    """Clișeele, plus facilitățile care nu sunt trecute în setari.json."""\n'
  '    despre = p.SETARI.get("despre_cabana", "").lower()\n'
  '    return [c.lower() for c in CLISEE_INTERZISE] + [f for f in ("saun", "ciubăr", "jacuzzi", "piscin") if f not in despre]\n\n\n'
  'def citeste_variante(raspuns, k):')
u('        "- Română corectă, cu diacritice. Recitește', '        "- Nu pomeni saună, ciubăr sau alte facilități care nu apar în detaliile cabanei.\\n"\n        "- Română corectă, cu diacritice. Recitește')
F.write_text(t, encoding="utf-8", newline="\n")
