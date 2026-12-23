"""Radar SERCOP Ecuador: resumen diario de contrataciones sobre plataformas abiertas."""
import csv, html, json, re, sys, time, unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
import requests

BASE = "https://datosabiertos.compraspublicas.gob.ec/PLATAFORMA"
NCO = "https://www.compraspublicas.gob.ec/ProcesoContratacion/compras/NCO/FrmNCOListado.cpe"

# EDITE AQUÍ sus palabras clave (mínimo 3 letras)
CLAVES = ["OJS", "Open Journal Systems", "OMP", "Open Monograph Press", "OCS", "Koha",
          "DOI", "Crossref", "DSpace", "revista científica", "repositorio institucional"]
ACADEMICAS = ["universidad", "universitario", "politecnica", "instituto superior",
              "instituto tecnologico", "investigacion", "senescyt"]

HOY = datetime.now(timezone(timedelta(hours=-5)))
DOCS = Path("docs")
avisos = []

def norm(t):
    return unicodedata.normalize("NFKD", str(t)).encode("ascii", "ignore").decode().lower()

def coincide(texto):
    t = norm(texto)
    return [c for c in CLAVES if re.search(rf"\b{re.escape(norm(c))}\b", t)]

def fila(fuente, ident, entidad, objeto, fecha, url):
    claves = coincide(objeto)
    if not claves:
        return None
    return dict(fuente=fuente, id=ident, entidad=entidad, objeto=objeto, fecha=fecha, url=url,
                claves=", ".join(claves),
                prioridad="SÍ" if any(a in norm(entidad) for a in ACADEMICAS) else "no")

def pedir(params):
    for intento in range(4):
        try:
            r = requests.get(f"{BASE}/api/search_ocds", params=params, timeout=(20, 60))
            r.raise_for_status()
            return r.json()
        except (requests.RequestException, ValueError) as e:
            error = e
            time.sleep(10 * (intento + 1))
    raise error

def buscar_ocds():
    anios = [HOY.year] + ([HOY.year - 1] if HOY.month == 1 else [])
    for anio in anios:
        for clave in CLAVES:
            pagina, total = 1, 1
            try:
                while pagina <= min(total, 20):
                    j = pedir({"year": anio, "search": clave, "page": pagina})
                    total = int(j.get("pages") or 1)
                    for d in j.get("data", []):
                        ocid = d.get("ocid", "")
                        comprador = d.get("buyerName") or d.get("buyer") or ""
                        if isinstance(comprador, dict):
                            comprador = comprador.get("name", "")
                        objeto = f"{d.get('title') or ''} {d.get('description') or ''}".strip()
                        f = fila("Procesos (OCDS)", ocid, comprador, objeto,
                                 str(d.get("date", ""))[:10], f"{BASE}/ocds/{ocid}")
                        if f:
                            yield f
                    pagina += 1
                    time.sleep(1.5)
            except Exception as e:
                avisos.append(f"Falló la búsqueda «{clave}» ({anio}): {e}")

def buscar_nco():
    """Necesidades de contratación (ínfima cuantía). Lee las tablas visibles del portal."""
    leidas = 0
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            nav = p.chromium.launch()
            pag = nav.new_page()
            pag.goto(NCO, timeout=90000, wait_until="networkidle")
            anterior = None
            for _ in range(50):
                filas = pag.eval_on_selector_all("table tr", """trs => trs
                    .filter(t => !t.querySelector('table'))
                    .map(t => ({celdas: [...t.cells].map(c => c.innerText.trim()),
                                url: t.querySelector('a[href*="Detalle"]')?.href || ''}))
                    .filter(f => f.celdas.length >= 4)""")
                if filas == anterior:
                    break
                anterior = filas
                for x in filas:
                    texto = " | ".join(x["celdas"])
                    codigo = re.search(r"NI?C-\d{13}-\d{4}-\d+", texto)
                    if not codigo:
                        continue
                    leidas += 1
                    entidad = next((c for c in x["celdas"] if any(a in norm(c) for a in ACADEMICAS)), "")
                    f = fila("Necesidad / proforma", codigo.group(), entidad or "(ver detalle)",
                             texto, "", x["url"] or NCO)
                    if f:
                        if entidad:
                            f["prioridad"] = "SÍ"
                        yield f
                sig = pag.locator("a:has-text('Siguiente')").first
                if not sig.count():
                    break
                sig.click()
                pag.wait_for_timeout(3000)
            nav.close()
    except Exception as e:
        avisos.append(f"Necesidades de contratación: error al leer el portal ({str(e)[:150]})")
    if not leidas:
        avisos.append(f"No se leyó NINGUNA necesidad de contratación. Revise a mano: {NCO}")
    else:
        avisos.append(f"Necesidades leídas: {leidas}. Compare con el portal para confirmar que están todas.")

def informe(filas, nuevas):
    e = html.escape
    def tabla(lista):
        if not lista:
            return "<p>Sin resultados.</p>"
        cuerpo = "".join(
            f"<tr><td>{e(f['prioridad'])}</td><td>{e(str(f['entidad']))}</td><td>{e(f['objeto'][:400])}</td>"
            f"<td>{e(f['claves'])}</td><td>{e(f['fecha'])}</td>"
            f"<td><a href='{e(f['url'])}'>{e(f['id'])}</a><br>{e(f['fuente'])}</td></tr>" for f in lista)
        return ("<div style='overflow-x:auto'><table><tr><th>Académica</th><th>Entidad</th><th>Objeto</th>"
                f"<th>Claves</th><th>Fecha</th><th>Fuente</th></tr>{cuerpo}</table></div>")
    pagina = ("<!doctype html><html lang='es'><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'><title>Radar SERCOP Ecuador</title>"
        "<style>:root{color-scheme:light dark}body{font-family:system-ui;margin:1rem}table{border-collapse:collapse;"
        "width:100%}td,th{border:1px solid #888;padding:6px;text-align:left;vertical-align:top}</style>"
        f"<h1>Radar SERCOP Ecuador</h1><p>Actualizado: {HOY:%d/%m/%Y %H:%M}</p>"
        + "".join(f"<p>⚠️ {e(a)}</p>" for a in avisos)
        + f"<h2>Nuevos ({len(nuevas)})</h2>{tabla(nuevas)}<h2>Todos ({len(filas)})</h2>{tabla(filas)}"
        "<p><a href='resultados.csv'>Descargar CSV</a></p></html>")
    (DOCS / "historial").mkdir(parents=True, exist_ok=True)
    (DOCS / "index.html").write_text(pagina, encoding="utf-8")
    (DOCS / "historial" / f"{HOY:%Y-%m-%d}.html").write_text(
        pagina.replace("'resultados.csv'", "'../resultados.csv'"), encoding="utf-8")

def main():
    DOCS.mkdir(exist_ok=True)
    estado = Path("vistos.json")
    vistos = set(json.loads(estado.read_text())) if estado.exists() else set()
    unicas = {f["id"]: f for f in [*buscar_ocds(), *buscar_nco()]}
    filas = sorted(unicas.values(), key=lambda f: (f["prioridad"] == "SÍ", f["fecha"]), reverse=True)
    nuevas = [f for f in filas if f["id"] not in vistos]
    informe(filas, nuevas)
    with open(DOCS / "resultados.csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, ["prioridad", "entidad", "objeto", "claves", "fecha", "fuente", "id", "url"])
        w.writeheader(); w.writerows(filas)
    estado.write_text(json.dumps(sorted(vistos | set(unicas))))
    resumen = [f"- **{f['entidad']}**: {f['objeto'][:200]} ([{f['id']}]({f['url']}))" for f in nuevas[:50]]
    Path("resumen.md").write_text("\n".join(resumen + [f"\n⚠️ {a}" for a in avisos]), encoding="utf-8")
    print(f"{len(filas)} resultados, {len(nuevas)} nuevos", *avisos, sep="\n")

if __name__ == "__main__":
    main()
