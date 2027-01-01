"""Build 3: the drawings. Each angle has its own picture, drawn with code: no photos, so no fake people and no fake food.

scene(name, rows) returns a picture of 960 x 700. Parts with data-s="1", "2", ... appear one after the other in videos.
"""
import html
import math
import random

INK, CREAM, LIME, TOM, GREEN = "#14231E", "#FAF7EE", "#DCEB6E", "#E8573C", "#17392F"
W, H = 960, 700
R = random.Random(7)
e = html.escape
FACE = '<g fill="#14231E"><circle cx="190" cy="206" r="10"/><circle cx="290" cy="206" r="10"/></g><path d="M214 226Q240 250 266 226" stroke="#14231E" stroke-width="7" fill="none" stroke-linecap="round"/><g fill="#E8573C" opacity=".45"><ellipse cx="164" cy="226" rx="15" ry="9"/><ellipse cx="316" cy="226" rx="15" ry="9"/></g>'


# ---------------------------------------------------------------- food and furniture
def pt(r0,r1,a0=0,a1=6.283):
    a=R.uniform(a0,a1); q=math.sqrt(R.uniform((r0/100)**2,(r1/100)**2))*100; return q*math.cos(a),q*math.sin(a)
def leaf(x,y,r,s,f): return f'<g transform="translate({x:.0f} {y:.0f}) rotate({r:.0f}) scale({s})"><path d="M-36 0C-16-25 16-25 38 0 16 24-16 24-36 0Z" fill="{f}"/><path d="M-32 0H32" stroke="#fff" stroke-opacity=".4" stroke-width="3"/></g>'
def grains(n,r0,r1,a0=0,a1=6.283): return "".join((lambda p:f'<ellipse cx="{p[0]:.0f}" cy="{p[1]:.0f}" rx="7.5" ry="3.6" transform="rotate({R.randint(0,180)} {p[0]:.0f} {p[1]:.0f})" fill="{R.choice(["#fffaf0","#f3e7c9","#eadbb5"])}"/>')(pt(r0,r1,a0,a1)) for _ in range(n))
def tomato(x,y,r): return f'<circle cx="{x}" cy="{y}" r="{r}" fill="#d9432b"/><circle cx="{x}" cy="{y}" r="{r*.76:.0f}" fill="#f2795c"/>'+"".join(f'<ellipse cx="{x+r*.42*math.cos(k*1.571+.5):.0f}" cy="{y+r*.42*math.sin(k*1.571+.5):.0f}" rx="{r*.22:.0f}" ry="{r*.15:.0f}" fill="#ffd9b0"/>' for k in range(4))
def cuke(x,y,r): return f'<circle cx="{x}" cy="{y}" r="{r}" fill="#2f7d4f"/><circle cx="{x}" cy="{y}" r="{r*.84:.0f}" fill="#d3ecae"/>'+"".join(f'<ellipse cx="{x+r*.36*math.cos(k*1.047):.0f}" cy="{y+r*.36*math.sin(k*1.047):.0f}" rx="4.5" ry="2.6" transform="rotate({k*60} {x+r*.36*math.cos(k*1.047):.0f} {y+r*.36*math.sin(k*1.047):.0f})" fill="#f6fbe4"/>' for k in range(6))
def salad():
    g='<circle r="120" fill="#3f8f5d"/>'+"".join(leaf(*pt(15,112),R.randint(0,360),R.uniform(.9,1.3),R.choice(["#5fae6c","#77bd74","#2f7d4f","#94cf7f"])) for _ in range(34))
    return g+tomato(-58,-34,27)+tomato(-34,58,24)+cuke(62,-50,25)+cuke(76,-8,23)+'<path d="M-22-6C-30-40 30-46 44-12 58 22 20 44-2 34-18 28-18 12-22-6Z" fill="#fffdf8"/><circle cx="12" cy="-2" r="19" fill="#f6b62e"/><circle cx="6" cy="-8" r="6" fill="#ffdc85"/>'
def pasta():
    g='<circle r="120" fill="#e3a93a"/>'
    for k in range(46):
        x,y=pt(0,92); r=R.randint(24,58); a=R.uniform(0,6.28); b=a+R.uniform(1.6,3.6); P=lambda t:(x+r*math.cos(t),y+r*math.sin(t)); p,q=P(a),P(b); arc=f'M{p[0]:.0f} {p[1]:.0f}A{r} {r} 0 {1 if b-a>3.14 else 0} 1 {q[0]:.0f} {q[1]:.0f}'
        g+=f'<path d="{arc}" stroke="#c98a22" stroke-width="13" fill="none" stroke-linecap="round"/><path d="{arc}" stroke="{R.choice(["#f7d070","#f3c555","#fadb8b"])}" stroke-width="9.5" fill="none" stroke-linecap="round"/>'
    return g+'<path d="M-56-12C-62-52-8-66 24-52 62-38 66 6 46 34 24 62-26 56-44 36-60 20-54 6-56-12Z" fill="#c93a22"/><path d="M-36-16C-38-40-4-48 18-38" stroke="#ef7a5e" stroke-width="9" fill="none" stroke-linecap="round"/>'+"".join(f'<rect x="{pt(0,48)[0]:.0f}" y="{pt(0,48)[1]:.0f}" width="16" height="6" rx="3" fill="#fff6dc" transform="rotate({R.randint(-50,50)})"/>' for _ in range(13))+leaf(6,-4,-35,.95,"#2f7d4f")+leaf(28,16,40,.8,"#5fae6c")
def curry():
    g='<circle r="120" fill="#e08b26"/>'+"".join((lambda p:f'<circle cx="{p[0]:.0f}" cy="{p[1]:.0f}" r="{R.randint(4,10)}" fill="#f2ab4d"/>')(pt(0,112)) for _ in range(26))
    g+='<path d="M10-120C-30-60 34-10 0 40-14 76 6 104 4 120H130V-120Z" fill="#f7eed6"/>'+grains(150,20,112,-1.25,1.3)
    for x,y in [(-62,-58),(-88,-10),(-44,-4),(-70,40),(-34,74),(-30,-84)]: g+=f'<rect x="{x-19}" y="{y-16}" width="38" height="32" rx="11" transform="rotate({x%50} {x} {y})" fill="#f6d9a0"/><rect x="{x-13}" y="{y-12}" width="22" height="8" rx="4" transform="rotate({x%50} {x} {y})" fill="#fdeecb"/>'
    for x,y in [(-92,24),(-56,-26),(-48,26),(-22,46),(-66,-88)]: g+=f'<circle cx="{x}" cy="{y}" r="9" fill="#5f9f43"/><circle cx="{x-3}" cy="{y-3}" r="3" fill="#b5dd8c"/>'
    return g+leaf(-8,-20,20,.75,"#2f7d4f")+leaf(-20,2,-40,.65,"#5fae6c")
def poke():
    g='<circle r="120" fill="#f7eed6"/>'+grains(150,0,114)
    for _ in range(17): x,y=pt(40,98,-2.9,-1.55); g+=f'<rect x="{x-15:.0f}" y="{y-13:.0f}" width="31" height="27" rx="7" transform="rotate({R.randint(-30,30)} {x:.0f} {y:.0f})" fill="#f07c55"/><path d="M{x-10:.0f} {y-5:.0f}l19 5M{x-10:.0f} {y+4:.0f}l19 5" stroke="#ffc7ac" stroke-width="3"/>'
    for _ in range(26): x,y=pt(34,102,-1.35,-.05); g+=f'<ellipse cx="{x:.0f}" cy="{y:.0f}" rx="12" ry="9" transform="rotate({R.randint(0,180)} {x:.0f} {y:.0f})" fill="{R.choice(["#7fbf4d","#93cf5f","#69a93c"])}"/>'
    for _ in range(34): x,y=pt(34,98,.15,1.45); a=R.randint(0,180); g+=f'<path d="M{x-16:.0f} {y:.0f}q16-12 32 0" transform="rotate({a} {x:.0f} {y:.0f})" stroke="{R.choice(["#7d3a78","#9b4f96","#c58bc0"])}" stroke-width="7" fill="none" stroke-linecap="round"/>'
    for x,y in [(-46,46),(-72,22),(-22,74)]: g+=cuke(x,y,24)
    return g+"".join((lambda p:f'<ellipse cx="{p[0]:.0f}" cy="{p[1]:.0f}" rx="3.6" ry="2" fill="#14231E"/>')(pt(0,100)) for _ in range(34))
def falafel():
    g='<circle r="120" fill="#ecd9ad"/><path d="M-8 4c18-16 34 12 10 24-36 16-64-22-40-54 34-40 100-16 96 36-4 56-84 84-130 40" stroke="#f8edcf" stroke-width="17" fill="none" stroke-linecap="round"/><path d="M-4 10c8 4 2 12-6 10-20-6-20-32 2-40" stroke="#c98a22" stroke-width="5" fill="none" stroke-linecap="round" opacity=".7"/>'
    for x,y,r in [(-52,-52,30),(4,-78,28),(-84,2,27),(56,-54,28)]: g+=f'<circle cx="{x}" cy="{y}" r="{r}" fill="#8a5525"/><circle cx="{x-5}" cy="{y-5}" r="{r*.74:.0f}" fill="#a96c33"/>'+"".join(f'<circle cx="{x+R.randint(-15,13)}" cy="{y+R.randint(-15,13)}" r="{R.choice([2,3])}" fill="{R.choice(["#6d3f18","#cf9657","#5f9f43"])}"/>' for _ in range(9))
    return g+tomato(70,38,23)+tomato(40,72,21)+leaf(-44,66,25,.95,"#2f7d4f")+leaf(-62,46,-20,.8,"#77bd74")
def side_bowl(face=False):
    R.seed(4)
    g=[]
    leaf=lambda x,y,r,s,f:f'<path transform="translate({x} {y}) rotate({r}) scale({s})" d="M0 0C14-26 52-30 78-4 54 20 16 22 0 0Z" fill="{f}"/><path transform="translate({x} {y}) rotate({r}) scale({s})" d="M6 0C30-6 50-7 70-4" stroke="#fff" stroke-opacity=".35" stroke-width="3" fill="none"/>'
    for x,y,r,s,f in [(70,92,-62,1,"#3f8f5d"),(120,70,-88,1.05,"#5fae6c"),(330,76,-60,1.05,"#3f8f5d"),(385,98,-28,.95,"#5fae6c"),(215,66,-100,.9,"#2f7d4f"),(270,70,-76,1,"#77bd74")]: g.append(leaf(x,y,r,s,f))
    g.append('<ellipse cx="240" cy="104" rx="196" ry="44" fill="#f0d9a0"/>')
    for _ in range(95):
        t=R.random()*6.28; q=math.sqrt(R.random()); x=240+186*q*math.cos(t); y=103+38*q*math.sin(t); g.append(f'<ellipse cx="{x:.0f}" cy="{y:.0f}" rx="8" ry="4.5" transform="rotate({R.randint(0,180)} {x:.0f} {y:.0f})" fill="{R.choice(["#f8e9bf","#e6c67f","#fff4d6"])}"/>')
    for x,y,r in [(112,92,27),(158,82,24),(128,114,22)]: g.append(f'<circle cx="{x}" cy="{y}" r="{r}" fill="#e8573c"/><circle cx="{x}" cy="{y}" r="{r*.72}" fill="#f58a6b"/>'+"".join(f'<ellipse cx="{x+r*.42*math.cos(k*2.09):.1f}" cy="{y+r*.42*math.sin(k*2.09):.1f}" rx="{r*.2}" ry="{r*.13}" fill="#ffd9b8"/>' for k in range(3)))
    g.append('<ellipse cx="246" cy="90" rx="46" ry="33" fill="#fffdf6"/><circle cx="250" cy="88" r="19" fill="#f6b62e"/><circle cx="244" cy="82" r="6" fill="#ffd978"/>')
    for x,y in [(318,84),(350,98),(322,112)]: g.append(f'<ellipse cx="{x}" cy="{y}" rx="29" ry="18" fill="#3f8f5d"/><ellipse cx="{x}" cy="{y}" rx="24" ry="14" fill="#cfe9a8"/><ellipse cx="{x}" cy="{y}" rx="11" ry="6" fill="#e6f5c9"/>')
    for x,y in [(198,118),(216,124),(284,122),(266,128),(392,106),(84,108)]: g.append(f'<circle cx="{x}" cy="{y}" r="9" fill="#d9a441"/><circle cx="{x-3}" cy="{y-3}" r="3" fill="#f2cf86"/>')
    return f'''<svg viewBox="0 0 480 290" class="bowl"><defs><linearGradient id="b" x1="0" x2="1"><stop offset="0" stop-color="#eef59f"/><stop offset=".55" stop-color="#DCEB6E"/><stop offset="1" stop-color="#b3c445"/></linearGradient></defs>
<ellipse cx="240" cy="276" rx="150" ry="12" fill="#000" opacity=".28"/><ellipse cx="240" cy="108" rx="212" ry="54" fill="#a8b93d"/>{"".join(g)}
<path d="M28 108C40 212 128 274 240 274S440 212 452 108C430 148 350 166 240 166S50 148 28 108Z" fill="url(#b)"/><path d="M28 108C50 148 130 166 240 166S430 148 452 108" stroke="#f8fbd0" stroke-width="7" fill="none" stroke-linecap="round"/>{FACE if face else ""}</svg>'''
def room(w, h, floor, top):   # the canteen that was never built: a dashed front view with tables, a lamp and a serving counter
    L=[]; p=L.append; t=206; y=floor-4
    p(f'M{t} {top}V{top+34}M{t-46} {top+72}Q{t} {top-4} {t+46} {top+72}Z')
    p(f'M{t-84} {y-92}H{t+84}M{t} {y-92}V{y}M{t-38} {y}H{t+38}')
    for k in (-1,1): p(f'M{t+k*146} {y-158}V{y}M{t+k*146} {y-60}H{t+k*84}V{y}')
    a,b=w-356,w-50
    p(f'M{a} {y-92}H{b}V{y}H{a}ZM{a+28} {y-92}V{y-176}M{b-28} {y-92}V{y-176}M{a+6} {y-176}H{b-6}')
    for k in range(3): x=a+71+k*82; p(f'M{x-30} {y-96}Q{x} {y-146} {x+30} {y-96}M{x} {y-121}V{y-132}')
    p(f'M{a} {y-62}H{b}')
    return f'<svg class="plan" viewBox="0 0 {w} {h}" width="{w}" height="{h}"><path d="{"".join(L)}"/></svg>'

FOOD = {"salad": salad, "curry": curry, "pasta": pasta, "falafel": falafel, "poke": poke}
RIMS = {"salad": (LIME, "#b3c445"), "curry": (TOM, "#b93c25"), "pasta": (CREAM, "#d8d2bd"), "falafel": ("#F2B8CF", "#cf88a6"), "poke": ("#8EC9C2", "#5f9f98")}


def top_bowl(food, x, y, scale, step=0):
    R.seed(food)
    rim, inner = RIMS[food]
    return (f'<g transform="translate({x} {y}) scale({scale})"><g class="pop" data-s="{step}"><circle cy="12" r="147" fill="#000" opacity=".28"/><circle r="146" fill="{rim}"/><circle r="146" fill="none" stroke="#fff" stroke-opacity=".35" stroke-width="5"/>'
            f'<circle r="128" fill="{inner}"/><clipPath id="c-{food}"><circle r="119"/></clipPath><g clip-path="url(#c-{food})">{FOOD[food]()}</g><circle r="119" fill="none" stroke="#14231E" stroke-opacity=".16" stroke-width="8"/></g></g>')


def svg(inner, w=W, h=H, style=""):
    return f'<svg viewBox="0 0 {w} {h}" width="{w}" height="{h}" style="position:absolute;left:0;top:0;overflow:visible;{style}">{inner}</svg>'


def text(t, x, y, w, h, size, step=0, css="", least=30):
    """A text box whose type shrinks until the text fits."""
    return f'<div class="t" data-t data-s="{step}" data-max="{size}" data-min="{least}" style="left:{x}px;top:{y}px;width:{w}px;height:{h}px;{css}"><span>{e(t)}</span></div>'


def debate(rows):
    spec = [(0, 38, CREAM), (1, 46, GREEN), (0, 54, CREAM), (1, 54, GREEN), (0, 46, CREAM), (1, 128, LIME)]
    top, out = [0, 86, 186, 302, 418, 508], ""
    for i, ((right, size, bg), y, (_, t)) in enumerate(zip(spec, top, rows), 1):
        last = i == 6
        side = "right:0;border-bottom-right-radius:10px" if right else "left:0;border-bottom-left-radius:10px"
        out += (f'<div class="bubble" data-t data-s="{i}" data-max="{size}" data-min="34" data-width="{900 if last else 760}" style="top:{y}px;{side};background:{bg};color:{CREAM if bg == GREEN else INK};'
                f'{"font-family:Bricolage;font-weight:800;letter-spacing:-.035em;line-height:1;padding:30px 54px 38px" if last else f"padding:{size * .34:.0f}px {size * .62:.0f}px"}"><span>{e(t)}</span></div>')
    return out


def subsidy(rows):
    fork = '<path d="M0 0V150Q0 196 34 206V640Q34 668 50 668T66 640V206Q100 196 100 150V0H84V140H72V0H58V140H42V0H28V140H16V0Z"/>'
    knife = '<path d="M12 0Q92 60 92 250Q92 330 66 372V640Q66 668 48 668T30 640V372H12Z"/>'
    plate = ('<defs><radialGradient id="p"><stop offset=".62" stop-color="#fff"/><stop offset=".68" stop-color="#e9e6da"/><stop offset=".71" stop-color="#fff"/><stop offset=".97" stop-color="#fbfaf4"/><stop offset="1" stop-color="#e2dfd2"/></radialGradient></defs>'
             f'<circle cx="480" cy="366" r="336" fill="#4b5510" opacity=".22"/><circle cx="480" cy="346" r="338" fill="url(#p)"/><g fill="{GREEN}"><g transform="translate(4 20)">{fork}</g><g transform="translate(952 20) scale(-1 1)">{knife}</g></g>')
    return (svg(plate) + text("bis zu", 330, 186, 300, 80, 64, 1, "font-family:Bricolage;font-weight:800;color:#14231E;justify-content:center")
            + text("7,80 €", 236, 256, 488, 240, 232, 2, "font-family:Bricolage;font-weight:800;font-stretch:78%;letter-spacing:-.015em;word-spacing:-.08em;color:#14231E;justify-content:center;white-space:nowrap"))


def five_tastes(rows):
    tray = f'<rect x="0" y="0" width="960" height="700" rx="88" fill="#245345"/><rect x="0" y="0" width="960" height="700" rx="88" fill="none" stroke="#3d7361" stroke-width="10"/><rect x="370" y="24" width="220" height="36" rx="18" fill="{GREEN}"/><rect x="370" y="640" width="220" height="36" rx="18" fill="{GREEN}"/>'
    spots = [("salad", 192, 186), ("curry", 768, 186), ("pasta", 480, 350), ("falafel", 192, 514), ("poke", 768, 514)]
    return svg(tray + "".join(top_bowl(f, x, y, 1.07, i) for i, (f, x, y) in enumerate(spots, 1)))


def canteen(rows):
    card = (f'<div class="card" data-s="1" style="left:0;top:0;width:960px;height:396px;padding:28px 40px"><div class="who"><i></i><div data-t><b>Ihre Kantine</b><span>Automatische Antwort: Abwesenheit</span></div></div></div>')
    return (f'<div class="plan">{room(W, H, H, 404)}</div><div style="position:absolute;left:352px;bottom:-4px;width:252px" data-s="3" class="pop">{side_bowl()}</div>' + card
            + text(rows[0][1], 40, 138, 880, 112, 39, 1, f"color:{INK};align-items:flex-start", 32) + text(rows[1][1], 40, 262, 880, 112, 39, 2, f"color:{INK};align-items:flex-start;font-weight:700", 32))


def receipt(rows):
    mins = [int("".join(ch for ch in b if ch.isdigit()) or 0) for _, b in rows]
    zig = "polygon(0 0,100% 0,100% 96%," + ",".join(f"{100 - i * 5}% {100 if i % 2 else 96}%" for i in range(1, 20)) + ",0 96%)"
    lines = "".join(text(a, 190, 146 + i * 72, 400, 64, 46, i + 1, f"color:{INK};font-weight:{800 if i == len(rows) - 1 else 500}") + text(f"{m} Min", 600, 146 + i * 72, 170, 64, 46, i + 1, f"color:{INK};justify-content:flex-end;font-weight:{800 if i == len(rows) - 1 else 500}") for i, ((a, _), m) in enumerate(zip(rows, mins)))
    y = 146 + len(rows) * 72 + 10
    return (f'<div style="position:absolute;inset:0;transform:rotate(-2deg)"><div style="position:absolute;left:140px;top:0;width:680px;height:704px;background:#fff;clip-path:{zig}"></div>'
            + text("BELEG MITTAGSPAUSE", 190, 34, 580, 56, 46, 0, f"color:{INK};justify-content:center;font-weight:800;letter-spacing:.04em") + text("Beispiel, frei erfunden", 190, 88, 580, 40, 30, 0, "color:#5b6660;justify-content:center")
            + lines + f'<div style="position:absolute;left:190px;top:{y}px;width:580px;border-top:5px dashed {INK}"></div>' + text("Summe", 190, y + 20, 280, 104, 64, len(rows) + 1, f"color:{INK};font-weight:800")
            + text(f"{sum(mins)} Min", 440, y + 20, 330, 104, 92, len(rows) + 1, f"color:{TOM};font-family:Bricolage;font-weight:800;justify-content:flex-end;letter-spacing:-.03em") + "</div>")


def fridge(rows):
    door = '<rect x="0" y="0" width="960" height="700" rx="60" fill="#f4f8f7"/><rect x="0" y="0" width="960" height="700" rx="60" fill="none" stroke="#5f9f98" stroke-width="8"/><rect x="40" y="90" width="26" height="420" rx="13" fill="#5f9f98"/>'
    spots, out = [(120, 40, 370, 270, -5, "#FFE27A"), (540, 110, 370, 280, 4, "#F2B8CF"), (200, 372, 620, 290, -2, LIME)], ""
    for i, ((x, y, w, h, a, c), (_, t)) in enumerate(zip(spots, rows), 1):
        out += (f'<div data-s="{i}" class="pop" style="position:absolute;left:{x}px;top:{y}px;width:{w}px;height:{h}px;--turn:{a}deg;transform:rotate({a}deg);background:{c};box-shadow:0 14px 26px #14231e33"><i style="position:absolute;left:50%;top:-16px;width:40px;height:40px;margin-left:-20px;border-radius:50%;background:{TOM}"></i>'
                f'<div class="t" data-t data-max="{92 if i == 3 else 74}" data-min="40" style="left:26px;top:30px;width:{w - 52}px;height:{h - 50}px;color:{INK};font-family:Caveat;font-weight:700;line-height:1;justify-content:center;text-align:center"><span>{e(t)}</span></div></div>')
    return f'<div style="position:absolute;left:0;top:0;width:960px;height:700px;">{svg(door)}</div>' + out


def job_ad(rows):
    out = f'<div class="card" style="left:0;top:0;width:960px;height:700px;background:#fff"></div>' + text("Wir bieten:", 56, 36, 600, 74, 52, 0, "color:#5b6660;font-weight:700")
    for i, (a, _) in enumerate(rows, 1):
        y, last = 122 + (i - 1) * 126, i == len(rows)
        if last:
            out += f'<div data-s="{i}" style="position:absolute;left:30px;top:{y + 4}px;width:900px;height:158px;border-radius:24px;background:{LIME}"></div>' + text(a, 62, y + 12, 836, 142, 92, i, f"color:{INK};font-family:Bricolage;font-weight:800;letter-spacing:-.03em")
        else:
            out += (f'<div class="t strike" data-t data-s="{i}" data-max="82" data-min="44" style="left:56px;top:{y}px;width:848px;height:112px;color:#3d4a45;font-family:Bricolage;font-weight:700;letter-spacing:-.03em"><span>{e(a)}'
                    f'<svg viewBox="0 0 100 20" preserveAspectRatio="none"><path d="M0 {12 + i % 2 * 3}Q25 4 50 10T100 {6 + i % 2 * 5}" stroke="{TOM}" stroke-width="5" fill="none" vector-effect="non-scaling-stroke" style="stroke-width:13px"/></svg></span></div>')
    return out


def calendar(rows):
    out, y = f'<div class="card" style="left:0;top:0;width:960px;height:700px;background:#fff"></div>' + text("Mittwoch, Bürotag", 48, 26, 860, 66, 46, 0, f"color:{INK};font-weight:800"), 104
    for i, (a, b) in enumerate(rows, 1):
        lunch = i == 3
        h = 232 if lunch else 108
        out += text(a, 48, y, 150, h, 40, i, f"color:#5b6660;font-weight:600")
        out += f'<div data-s="{i}" style="position:absolute;left:214px;top:{y + 6}px;width:700px;height:{h - 12}px;border-radius:20px;background:{LIME if lunch else "#e9ecea"};border-left:12px solid {GREEN if lunch else "#a9b3ae"}"></div>'
        out += text(b, 256, y + 6, 430 if lunch else 636, h - 12, 66 if lunch else 44, i, f"color:{INK};font-weight:{800 if lunch else 500};" + ("font-family:Bricolage;letter-spacing:-.03em;line-height:1" if lunch else ""))
        if lunch:
            out += svg(top_bowl("curry", 800, y + h / 2, .68, i))
        y += h + 10
    return out


def diary(rows):
    lines = "".join(f'<i style="position:absolute;left:0;right:0;top:{y}px;border-top:3px solid #d9d3ee"></i>' for y in range(60, 700, 66))
    out = f'<div class="card" style="left:0;top:0;width:610px;height:700px;background:#fffdf5;overflow:hidden">{lines}<i style="position:absolute;left:74px;top:0;bottom:0;border-left:4px solid #f0a9a0"></i></div>'
    for i, (a, b) in enumerate(rows, 1):
        y = 20 + (i - 1) * 168
        out += text(a, 96, y, 480, 46, 40, i, f"color:{TOM};font-family:Caveat;font-weight:700") + text(b, 96, y + 42, 490, 112, 54, i, f"color:{INK};font-family:Caveat;font-weight:700;line-height:1;align-items:flex-start", 38)
    return out + f'<div style="position:absolute;left:560px;top:330px;width:430px" class="pop" data-s="1">{side_bowl(True)}</div>'


ICON = {"rain": '<path d="M26 62a22 22 0 0 1 4-43 30 30 0 0 1 57 9 18 18 0 0 1-3 34Z" fill="#fff" stroke="#14231E" stroke-width="5"/><path d="M36 76l-7 16M58 76l-7 16M80 76l-7 16" stroke="#2d6fb5" stroke-width="7" stroke-linecap="round"/>',
        "wind": '<path d="M8 38H70a15 15 0 1 0-14-20M8 58H90a15 15 0 1 1-14 20M8 78H50" stroke="#14231E" stroke-width="7" fill="none" stroke-linecap="round"/>',
        "fog": '<path d="M12 26H88M24 46H98M8 66H78M30 86H92" stroke="#6b7c86" stroke-width="9" stroke-linecap="round"/>',
        "storm": '<path d="M26 58a22 22 0 0 1 4-43 30 30 0 0 1 57 9 18 18 0 0 1-3 34Z" fill="#c9d3d8" stroke="#14231E" stroke-width="5"/><path d="M60 54L44 78H60L50 98L78 70H62L70 54Z" fill="#F6B62E" stroke="#14231E" stroke-width="3"/>',
        "sun": '<g stroke="#E8573C" stroke-width="8" stroke-linecap="round"><path d="M52 2V14M52 90V102M2 52H14M90 52H102M17 17L25 25M79 79L87 87M87 17L79 25M25 79L17 87"/></g><circle cx="52" cy="52" r="27" fill="#F6B62E" stroke="#14231E" stroke-width="5"/>'}


def weather(rows):
    out = ""
    for i, ((a, b), icon) in enumerate(zip(rows, ("rain", "wind", "fog", "storm", "sun")), 1):
        y, sun = (i - 1) * 134, i == 5
        h = 160 if sun else 122
        out += f'<div data-s="{i}" style="position:absolute;left:0;top:{y}px;width:960px;height:{h}px;border-radius:26px;background:{LIME if sun else "#ffffffc9"}"></div>' + text(a, 34, y, 110, h, 58, i, f"color:{INK};font-family:Bricolage;font-weight:800")
        out += f'<svg data-s="{i}" viewBox="0 0 104 104" style="position:absolute;left:150px;top:{y + h / 2 - 47}px;width:94px;height:94px">{ICON[icon]}</svg>' + text(b, 278, y + 6, 650, h - 12, 58 if sun else 48, i, f"color:{INK};font-weight:{800 if sun else 600}", 36)
    return out


def order_list(rows):
    out = ('<div class="card" style="left:0;top:0;width:960px;height:700px;background:#fff;overflow:hidden"><i style="position:absolute;left:0;right:0;top:0;height:58px;background:#e3e9e5"></i><i style="position:absolute;left:0;top:0;bottom:0;width:70px;background:#e3e9e5"></i>'
           + "".join(f'<i style="position:absolute;left:0;right:0;top:{y}px;border-top:3px solid #c5cfc9"></i>' for y in (58, 142, 264, 386, 508, 630)) + "".join(f'<i style="position:absolute;top:0;bottom:0;left:{x}px;border-left:3px solid #c5cfc9"></i>' for x in (70, 400)) + "</div>")
    grey = "color:#5b6660;justify-content:center;font-weight:600"
    out += text("A", 72, 4, 326, 52, 32, 0, grey) + text("B", 402, 4, 556, 52, 32, 0, grey) + text("1", 2, 60, 66, 80, 32, 0, grey) + text("Abteilung", 96, 62, 290, 78, 40, 0, f"color:{INK};font-weight:800") + text("Wunsch", 426, 62, 500, 78, 40, 0, f"color:{INK};font-weight:800")
    for i, (a, b) in enumerate(rows, 1):
        y, last = 142 + (i - 1) * 122, i == len(rows)
        out += text(str(i + 1), 2, y + 2, 66, 118, 32, 0, grey) + (f'<i data-s="{i}" style="position:absolute;left:402px;top:{y + 3}px;width:555px;height:119px;background:#ffd9d0;border:6px solid {TOM}"></i>' if last else "")
        out += text(a, 96, y + 4, 290, 114, 46, i, f"color:{INK};font-weight:600") + text(b, 430, y + 4, 510, 114, 52, i, f"color:{INK};font-weight:{800 if last else 500}", 36)
    return out + text("Summe: ???", 430, 634, 500, 62, 40, len(rows), f"color:{TOM};font-weight:800")


def weggla(rows):
    def sausage(x, y, step, turn=0):
        marks = "".join(f'<path d="M{x + 92 + k * 104} {y + 14}l34 54" stroke="#6b2f14" stroke-width="12" stroke-linecap="round" opacity=".6"/>' for k in range(7))
        return (f'<g data-s="{step}" class="pop"><g transform="rotate({turn} {x + 410} {y + 41})"><path d="M{x + 4} {y + 41}q-24-16-34 4M{x + 816} {y + 41}q24-16 34 4" stroke="#8a4319" stroke-width="11" fill="none" stroke-linecap="round"/>'
                f'<rect x="{x}" y="{y}" width="820" height="82" rx="41" fill="#b5602c"/><rect x="{x}" y="{y}" width="820" height="82" rx="41" fill="none" stroke="#8a4319" stroke-width="5"/><rect x="{x + 34}" y="{y + 11}" width="750" height="17" rx="8" fill="#e09a63" opacity=".85"/>{marks}</g></g>')
    lid = ('<path d="M196 352Q160 110 480 92Q800 110 764 352Z" fill="#dd9f4e"/><path d="M262 262Q282 156 440 132" stroke="#f3c98a" stroke-width="22" fill="none" stroke-linecap="round"/>'
           '<path d="M376 118Q470 210 600 128M480 96Q470 180 520 236" stroke="#b97a32" stroke-width="11" fill="none" stroke-linecap="round"/><path d="M196 352H764Q768 384 750 392H210Q192 384 196 352Z" fill="#f7e3b4"/>')
    base = '<path d="M206 556H754Q770 690 620 692H340Q190 690 206 556Z" fill="#d99a4a"/><path d="M206 540H754Q764 578 744 590H216Q196 578 206 540Z" fill="#f7e3b4"/>'
    mustard = '<path d="M250 372q32-26 64 0t64 0 64 0 64 0 64 0 64 0 64 0 64 0" stroke="#F6B62E" stroke-width="20" fill="none" stroke-linecap="round" data-s="3"/>'
    return svg(f'<ellipse cx="480" cy="696" rx="300" ry="16" fill="#000" opacity=".28"/>{base}{sausage(88, 384, 1, -2)}{sausage(48, 428, 2, 1)}{sausage(84, 478, 3, -1)}{lid}{mustard}')


SCENES = {"debate": debate, "subsidy": subsidy, "five_tastes": five_tastes, "canteen": canteen, "receipt": receipt, "fridge": fridge, "job_ad": job_ad,
          "calendar": calendar, "diary": diary, "weather": weather, "list": order_list, "weggla": weggla}
SMALL_PRINT = {"subsidy": "Höchstbetrag. Voraussetzungen bitte mit der Steuerberatung klären."}


def scene(name, rows):
    return SCENES[name](rows)
