"""Orthographic, Z-buffered raster drawings from the same OCC solids as the STEP."""

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from enclosure import KEYS, ROOT, colors, parts, refs, W, L, H, DISPLAY_Y, ACTIVE_W, ACTIVE_L, GLASS_TOP, BATTERY_Y, rect

BG = (232, 235, 233)
INK = (30, 45, 49)
DIM = (72, 99, 106)
PAL = {
    **colors,
    "upper_shell": "#fbfaf5",
    "lower_shell": "#f1f0eb",
    "glass_envelope": "#11161a",
    "module_pcb": "#327b69",
    "module_rear_keepout": "#667274",
    "brass_controls": "#c59c59",
    "brass_tail": "#c59c59",
    "protected_cell_limit": "#adbec8",
    "expansion_pcb": "#467964",
    "lra_envelope": "#989eac",
    "beeper_envelope": "#454354",
    "side_switch": "#615f60",
    "usb_socket_reference": "#8d969a",
}
OUT = ROOT / "drawings"


def font(size, bold=False):
    return ImageFont.truetype("DejaVuSans" + ("-Bold" if bold else "") + ".ttf", size)


def mesh(shape):
    v, t = shape.val().tessellate(0.07, 0.17)
    return np.array([p.toTuple() for p in v]), np.asarray(t)


meshes = {n: mesh(v) for n, v in {**parts, **refs}.items()}


def unit(v):
    return np.asarray(v) / np.linalg.norm(v)


def projection(names, size, eye, up, delta=None):
    w, h = size
    normal = unit(eye)
    right = unit(np.cross(up, normal))
    vertical = np.cross(normal, right)
    rot = np.array([right, -vertical, normal])
    objects = []
    xyz = []
    for name in names:
        v, t = meshes[name]
        v = v + np.asarray((delta or {}).get(name, (0, 0, 0)))
        projected = v @ rot.T
        objects.append((name, v, t, projected))
        xyz.append(projected)
    allv = np.vstack(xyz)
    lo = allv.min(axis=0)
    hi = allv.max(axis=0)
    scale = min((w - 28) / (hi[0] - lo[0]), (h - 28) / (hi[1] - lo[1]))
    shift = np.array([w, h]) * 0.5 - (lo[:2] + hi[:2]) * 0.5 * scale
    pix = np.empty((h, w, 3), dtype=np.uint8)
    pix[:] = BG
    depth = np.full((h, w), -np.inf)
    light = unit(normal + 0.55 * vertical - 0.4 * right)
    for name, v, faces, p in objects:
        p = p.copy()
        p[:, :2] = p[:, :2] * scale + shift
        hx = PAL.get(name, "#51575c").lstrip("#")
        color = np.array([int(hx[j : j + 2], 16) for j in (0, 2, 4)])
        key_name = name in {k for k, *_ in KEYS}
        for ids in faces:
            a, b, c = p[ids]
            world = v[ids]
            n = np.cross(world[1] - world[0], world[2] - world[0])
            ln = np.linalg.norm(n)
            if ln < 1e-10 or n @ normal <= 0:
                continue
            x0 = max(0, int(np.floor(min(a[0], b[0], c[0]))))
            x1 = min(w - 1, int(np.ceil(max(a[0], b[0], c[0]))))
            y0 = max(0, int(np.floor(min(a[1], b[1], c[1]))))
            y1 = min(h - 1, int(np.ceil(max(a[1], b[1], c[1]))))
            if x1 < x0 or y1 < y0:
                continue
            Y, X = np.ogrid[y0 : y1 + 1, x0 : x1 + 1]
            X = X + 0.5 - a[0]
            Y = Y + 0.5 - a[1]
            dx, dy, dz = b - a
            ex, ey, ez = c - a
            det = dx * ey - ex * dy
            if abs(det) < 1e-10:
                continue
            u = (ey * X - ex * Y) / det
            q = (-dy * X + dx * Y) / det
            z = a[2] + u * dz + q * ez
            buf = depth[y0 : y1 + 1, x0 : x1 + 1]
            mask = (u >= -1e-7) & (q >= -1e-7) & (u + q <= 1.0000001) & (z > buf)
            buf[mask] = z[mask]
            ink = (
                color * 0.45
                if key_name and np.min(meshes[name][0][ids, 2]) > 13.9
                else color
            )
            pix[y0 : y1 + 1, x0 : x1 + 1][mask] = np.clip(
                ink * (0.65 + 0.35 * max(0, n @ light / ln)), 0, 255
            ).astype("uint8")
            if name == "glass_envelope" and n[2]/ln > .9 and not delta:
                wx=world[0,0]+u*(world[1,0]-world[0,0])+q*(world[2,0]-world[0,0])
                wy=world[0,1]+u*(world[1,1]-world[0,1])+q*(world[2,1]-world[0,1])
                tx=(wx/ACTIVE_W+.5)*410;ty=(.5-(wy-DISPLAY_Y)/ACTIVE_L)*502
                active=mask&(tx>=0)&(tx<410)&(ty>=0)&(ty<502)
                tx=np.clip(tx.astype(int),0,409);ty=np.clip(ty.astype(int),0,501)
                pix[y0:y1+1,x0:x1+1][active]=TEXTURE[ty[active],tx[active]]
    return Image.fromarray(pix), scale, shift, rot


def title(img, heading, sub):
    d = ImageDraw.Draw(img)
    d.text((52, 34), heading, font=font(39, True), fill=INK)
    d.text((54, 92), sub, font=font(19), fill=DIM)
    d.line((54, 132, img.width - 54, 132), fill=(178, 191, 187), width=2)


def screen_texture():
    im=Image.new("RGB",(410,502),(10,14,18));d=ImageDraw.Draw(im)
    d.text((205,35),"Телевизор",font=font(26,True),fill=(240,244,244),anchor="mm")
    d.text((205,69),"Гостиная",font=font(18),fill=(146,168,173),anchor="mm")
    d.ellipse((67,113,343,389),outline=(190,220,216),width=4)
    d.ellipse((153,199,257,303),fill=(27,43,47),outline=(70,111,115),width=2)
    d.text((205,251),"OK",font=font(28,True),fill=(242,247,246),anchor="mm")
    for x,y,pts in [(205,139,[(198,144),(205,137),(212,144)]),(205,362,[(198,356),(205,363),(212,356)]),(91,251,[(96,244),(89,251),(96,258)]),(319,251,[(314,244),(321,251),(314,258)])]:
        d.line(pts,fill=(234,240,237),width=4)
    d.text((205,427),"Громкость  35%",font=font(22),fill=(235,241,239),anchor="mm")
    d.rounded_rectangle((69,456,341,464),radius=4,fill=(40,57,61));d.rounded_rectangle((69,456,164,464),radius=4,fill=(132,205,187))
    d.text((205,487),"Наведи · коснись",font=font(13),fill=(130,150,155),anchor="mm")
    return np.asarray(im)
TEXTURE=screen_texture()

def main():
    OUT.mkdir(exist_ok=True);names=list(meshes)
    img=Image.new("RGB",(1600,1120),BG)
    title(img,"Smart Remote · белый и тонкий","Ревизия B · 146 × 50 × 14,5 мм · AMOLED 2,06″ · боковая кнопка справа")
    hero,_,_,_=projection(names,(965,855),(100,-120,235),(0,1,0))
    front,_,_,_=projection(names,(350,795),(0,0,1),(0,1,0))
    img.paste(hero,(44,157));img.paste(front,(1160,164))
    d=ImageDraw.Draw(img);d.text((82,1024),"Белый PLA · утопленные кнопки с рельефом · плоские ножки TPU",font=font(24,True),fill=INK)
    d.text((82,1065),"Геометрия из CAD. Интерфейс показан для примера; посадка модуля требует проверки на образце.",font=font(17),fill=DIM)
    img.save(OUT/"assembled.png",optimize=True);img.save(OUT/"hero-white.png",optimize=True)
    img=Image.new("RGB",(1460,1060),BG);title(img,"Dimensions and thickness","Revision B · nominal CAD dimensions · all values in millimetres")
    front,scale,shift,_=projection(names,(430,770),(0,0,1),(0,1,0));px,py=112,170;img.paste(front,(px,py));d=ImageDraw.Draw(img)
    def f(x,y):return (round(px+shift[0]+scale*x),round(py+shift[1]-scale*y))
    x0,yt=f(-W/2,L/2);x1,yb=f(W/2,-L/2)
    d.line((x0-45,yt,x0-45,yb),fill=DIM,width=2)
    for yy in (yt,yb):d.line((x0-52,yy,x0,yy),fill=DIM,width=2)
    d.text((x0-55,(yt+yb)//2),"146",font=font(24,True),fill=INK,anchor="rm")
    d.line((x0,yb+23,x1,yb+23),fill=DIM,width=2)
    for xx in (x0,x1):d.line((xx,yb,xx,yb+30),fill=DIM,width=2)
    d.text(((x0+x1)//2,yb+32),"50",font=font(24,True),fill=INK,anchor="mt")
    side,_,_,_=projection(names,(780,190),(1,0,0),(0,0,1));img.paste(side,(604,190))
    labels=[("Rigid shell","14.5 mm"),("Including TPU feet","15.1 mm"),("Right clutch recess","0.20 mm"),("Glass below face rim","0.55 mm"),("Key icons below face rim","0.50 mm"),("AMOLED active area","33.09 × 40.51 mm"),("Two removable brass inserts","2.0 + 3.0 mm")]
    for i,(k,v) in enumerate(labels):
        yy=449+i*56;d.text((635,yy),k,font=font(22),fill=INK);d.text((1370,yy),v,font=font(23,True),fill=INK,anchor="rt")
    d.text((54,1006),"Bare module glass, rear stack, USB and service-button locations are fit parameters pending measurement.",font=font(17),fill=DIM)
    img.save(OUT/"dimensions.png",optimize=True)
    # Dimension comparison uses the true old and new proportions at the same scale.
    img=Image.new("RGB",(1500,810),BG);title(img,"34% thinner body","Revision A: 134 × 52 × 22 mm     Revision B: 146 × 50 × 14.5 mm")
    d=ImageDraw.Draw(img);sc=7.;x=185;y=240
    d.rounded_rectangle((x,y,x+134*sc,y+22*sc),radius=18,fill=(131,150,157));d.text((x,y-40),"A / 22.0 mm",font=font(25,True),fill=INK)
    y=501;d.rounded_rectangle((x,y,x+146*sc,y+14.5*sc),radius=18,fill=(250,249,245),outline=(152,164,164),width=2);d.text((x,y-40),"B / 14.5 mm",font=font(25,True),fill=INK)
    d.text((185,686),"Separate cell bay · flat ballast sheets · no battery beneath the screen",font=font(24),fill=INK)
    d.text((185,732),"The 12 mm length increase keeps the validated carrier and a protected cell without squeezing the pouch.",font=font(18),fill=DIM)
    img.save(OUT/"comparison.png",optimize=True)
    offsets={}
    for n in names:
        if n=="upper_shell":z=85
        elif n=="edge_marker_optional":z=89
        elif n in [k for k,*_ in KEYS] or n=="side_clutch":z=56
        elif n.startswith("lightguide_"):z=50
        elif n=="glass_envelope":z=42
        elif n.startswith("module_"):z=35
        elif n.startswith("display_saddle"):z=25
        elif n.startswith("switch_") or n=="side_switch":z=24
        elif n=="expansion_pcb" or n.startswith("carrier_part_"):z=20
        elif n=="protected_cell_limit" or n.startswith("brass") or n in ("lra_envelope","beeper_envelope"):z=8
        elif n.startswith("foot_"):z=-7
        else:z=0
        offsets[n]=(0,0,z)
    img=Image.new("RGB",(1500,1140),BG);title(img,"Assembly layers","Revision B · white shells · components are fitting envelopes · screws omitted")
    render,_,_,_=projection(names,(925,950),(100,-140,75),(0,0,1),offsets);img.paste(render,(24,150));d=ImageDraw.Draw(img)
    rows=[("Face shell","White, softly rounded rim"),("Controls and optics","Four guarded keys; right clutch"),("AMOLED module","2.06-inch glass, board, rear space"),("Saddles and carrier","Independent removable mounts"),("Three longitudinal bays","Display / controls / protected cell"),("Flat ballast sheets","2 mm under keys; 3 mm under tray"),("Underside and TPU feet","Five service screws; table clearance")]
    for i,(a,b) in enumerate(rows):
        yy=200+i*118;d.text((980,yy),a,font=font(23,True),fill=INK);d.text((980,yy+37),b,font=font(16),fill=DIM)
    img.save(OUT/"exploded.png",optimize=True)
    # Longitudinal cutaway removes the left half of each actual CAD solid.
    cutbox=rect(60,180,100,30,0,-10)
    section=[]
    for n,shape in {**parts,**refs}.items():
        cut=shape.intersect(cutbox)
        if not cut.solids().vals():continue
        nn=n+"_section";meshes[nn]=mesh(cut);PAL[nn]=PAL.get(n,"#728a81");section.append(nn)
    img=Image.new("RGB",(1600,850),BG);title(img,"Longitudinal section","Actual solid cutaway · separate cell bay and flat inserts define the thinner packaging")
    render,_,_,_=projection(section,(1480,540),(-130,-140,160),(0,0,1));img.paste(render,(60,160));d=ImageDraw.Draw(img)
    d.text((70,747),"Cell above a rigid 0.7 mm tray; 6.5 mm pouch envelope includes clearance over the 4.75 mm reference pack.",font=font(20),fill=INK)
    d.text((70,789),"No brass under the radio/display bay. Thin solder tails, physical module fit and charging temperatures require bench checks.",font=font(17),fill=DIM)
    img.save(OUT/"section.png",optimize=True)
    # Actual right-flank geometry cropped around the thumb control.
    crop=rect(18,29,16,20,11.5,-.7)
    detail=[]
    for n,shape in {**parts,**refs}.items():
        cut=shape.intersect(crop)
        if not cut.solids().vals():continue
        nn=n+"_thumb";meshes[nn]=mesh(cut);PAL[nn]=PAL.get(n,"#728a81");detail.append(nn)
    img=Image.new("RGB",(1500,900),BG)
    title(img,"Правая кнопка под большой палец","Настоящая геометрия CAD · бортик защищает от случайного нажатия")
    render,scale,shift,_=projection(detail,(850,520),(1,0,0),(0,0,1));img.paste(render,(54,174));d=ImageDraw.Draw(img)
    d.text((955,213),"10,8 × 5,4 мм",font=font(33,True),fill=INK)
    d.text((955,260),"Площадка пальца",font=font(22),fill=DIM)
    d.text((955,343),"Утоплена на 0,20 мм",font=font(25,True),fill=INK)
    d.text((955,393),"Ход проверен до 0,35 мм",font=font(22),fill=DIM)
    d.text((955,476),"Нажатие внутрь корпуса",font=font(24,True),fill=INK)
    d.text((955,523),"Независимый тактовый контакт",font=font(19),fill=DIM)
    d.text((60,752),"Кнопка справа под экраном. Удержание — указатель; двойное нажатие — клик; долгое — меню.",font=font(21),fill=INK)
    d.text((60,801),"Механический ход проверен в CAD; усилие, комфорт и защита от нажатия требуют физического образца.",font=font(18),fill=DIM)
    img.save(OUT/"right-clutch.png",optimize=True)
if __name__=="__main__":main()
