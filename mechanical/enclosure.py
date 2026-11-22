"""Slim white revision B; mm, +Y nose, +X right, +Z face.
Vendor glass and rear heights remain fit parameters, not measurements.
Cell, controls and display occupy separate longitudinal bays.
"""
import json
import math
from pathlib import Path
import cadquery as cq
from cadquery import exporters
ROOT = Path(__file__).resolve().parent
W, L, H = 50.0, 146.0, 14.5
SEAM, WALL, FLOOR = 5.8, 1.6, 1.6
DISPLAY_Y = 41.0
MOD_W, MOD_L, MOD_H = 37.2, 45.25, 8.5
PCB_BOTTOM = 10.3
GLASS_W, GLASS_L, GLASS_TOP = 40.0, 48.8, 13.95
ACTIVE_W, ACTIVE_L = 33.09, 40.51
USB_Y, USB_Z = DISPLAY_Y, 9.0
PCB_Z, PCB_Y = 5.9, -14.0
KEYS = [("back", -10, -6), ("power", 10, -6), ("voice", -10, -22), ("play_pause", 10, -22)]
SCREWS = [(-16.5, 68), (16.5, 68), (-22, -38), (22, -38), (-22, 11)]
LED_XY = {"left": (-9.0, 3.0), "right": (9.0, 3.0)}
BATTERY_Y, BATTERY_Z = -52.5, 5.80
CLUTCH_Y, CLUTCH_Z = 11.5, 9.8

def rect(w,l,h,x,y,z,r=0):
    b=cq.Workplane("XY").box(w,l,h,centered=(True,True,False))
    if r:b=b.edges("|Z").fillet(r)
    return b.translate((x,y,z))
def pin(d,h,x,y,z):return cq.Workplane("XY").circle(d/2).extrude(h).translate((x,y,z))
def wire_port(w,h,length,y,z):return cq.Workplane("XZ").rect(w,h).extrude(length).translate((0,y,z))
def ring(w,l,h,x,y,z,wall,r=1):return rect(w,l,h,x,y,z,r).cut(rect(w-2*wall,l-2*wall,h+.2,x,y,z-.1,max(.25,r-wall)))
def stroke(x1,y1,x2,y2,w,z,h):return rect(math.hypot(x2-x1,y2-y1)+w,w,h,0,0,z,w*.49).rotate((0,0,0),(0,0,1),math.degrees(math.atan2(y2-y1,x2-x1))).translate(((x1+x2)/2,(y1+y2)/2,0))
parts,colors,refs,print_rot={},{},{},{}
def add(name,obj,color="#f6f5f0",rotation=None):
    parts[name],colors[name]=obj,color
    if rotation:print_rot[name]=rotation
bottom=rect(W,L,SEAM,0,0,0,9).edges("<Z").fillet(1.05).cut(rect(W-2*WALL,L-2*WALL,SEAM,0,0,FLOOR,7.4))
top=rect(W,L,H-SEAM,0,0,SEAM,9).edges(">Z").fillet(1.25).cut(rect(W-2*WALL,L-2*WALL,H-SEAM+.4,0,0,SEAM-2,7.4))
for x,y in SCREWS:
    bottom=bottom.union(pin(5.0,SEAM-1.1,x,y,1.1)).cut(pin(2.4,SEAM+.1,x,y,0)).cut(pin(4.3,1.15,x,y,0))
    top=top.union(pin(5.0,H-SEAM-.6,x,y,SEAM)).cut(pin(1.7,5.5,x,y,SEAM-.01))
for s,y in [(-1,-14),(1,-14),(-1,44),(1,60)]:
    bottom=bottom.union(rect(2,6,1.1,s*23.1,y,SEAM-1.1,.4)).union(rect(1.0,5.5,1.8,s*22.9,y,SEAM-.2,.3))
    top=top.cut(rect(1.65,6.1,2.3,s*22.9,y,SEAM-.2,.35))
for x in (-17,17):
    for y in (2,-30):bottom=bottom.union(pin(5,PCB_Z-1.2,x,y,1.2)).cut(pin(1.7,3.9,x,y,PCB_Z-3.9))
# Flat ballast under controls; motor sits in an isolated nonconductive through-seat.
mx,my=0.,-15.
brass_control=rect(30,28,2,0,PCB_Y,1.8,1).cut(pin(14,2.3,mx,my,1.7))
bottom=bottom.union(ring(32.8,30.8,2.2,0,PCB_Y,FLOOR,1.2,2))
bottom=bottom.union(pin(12.8,2.1,mx,my,FLOOR).cut(pin(10.6,2.3,mx,my,FLOOR)).cut(rect(4,6,2.4,mx,my+5,FLOOR)))
refs["brass_controls"]=brass_control
refs["lra_envelope"]=pin(10.4,4.1,mx,my,1.65)
# Cell bay: rigid insulating tray over the second flat ballast sheet.
tray_wall=ring(41,34.5,10.8,0,BATTERY_Y,FLOOR,1.2,3).cut(rect(7,4,4,0,BATTERY_Y+17,FLOOR+7))
tray_floor=rect(39,32.5,.7,0,BATTERY_Y,4.95,1.8)
bottom=bottom.union(tray_wall).union(tray_floor)
refs["brass_tail"]=rect(34,28,3,0,BATTERY_Y,1.8,1)
refs["protected_cell_limit"]=rect(38,31.5,6.5,0,BATTERY_Y,BATTERY_Z,2)
# Beeper body attaches to roof; its sound opening faces the free air path ahead of PCB.
bx,by=0.,11.5
beeper_seat=pin(12.3,1.7,bx,by,11.2).cut(pin(10.1,1.9,bx,by,11.1)).cut(rect(3,5,2,bx+5,by,11.1))
top=top.union(beeper_seat)
refs["beeper_envelope"]=pin(9.9,5.3,bx,by,7.6)
for dx,dy in [(0,0),(2,0),(-2,0),(0,2),(0,-2)]:bottom=bottom.cut(pin(1.3,FLOOR+.1,bx+dx,by+dy,0))
# Removable saddles bear on inspected perimeter PCB lands, not glass or battery.
for idx,yy in enumerate((20.,62.)):
    saddle=rect(46,3.2,1.2,0,yy,9.,1).cut(rect(31,4,1.4,0,yy,8.9))
    outer=17.5 if idx==0 else 64.5
    saddle=saddle.union(rect(35.5,2.0,1.2,0,outer,9.,.6))
    for x in (-20.5,20.5):
        top=top.union(pin(4.4,2.7,x,yy,10.2)).cut(pin(1.7,2.6,x,yy,10.19))
        saddle=saddle.cut(pin(2.3,1.5,x,yy,8.9))
    add("display_saddle_"+str(idx+1),saddle)
top=top.cut(rect(GLASS_W+.6,GLASS_L+.6,2.2,0,DISPLAY_Y,12.55,9.3)).cut(rect(37.8,46.4,5,0,DISPLAY_Y,11.,8.3))
top=top.cut(rect(14,12.5,6.3,24,USB_Y,USB_Z-3.15,1.1))
for yy in (USB_Y-10.2,USB_Y+10.2):
    guide=cq.Workplane("YZ").center(yy,USB_Z).circle(1.65).extrude(4.9).translate((19.,0,0))
    bore=cq.Workplane("YZ").center(yy,USB_Z).circle(1.05).extrude(6.2).translate((18.8,0,0))
    top=top.union(guide).cut(bore)
# Four recessed captive keys; icons reach z14.00, 0.50 mm below rim.
for name,x,y in KEYS:
    top=top.cut(rect(13.8,10.8,3.4,x,y,12.9,2.3)).cut(rect(15.6,12.6,.8,x,y,12.45,2.9))
    cap=rect(15,12,.65,x,y,12.4,2.8).union(rect(13.1,10.1,.60,x,y,13.05,2)).union(pin(3,.55,x,y,11.85))
    def mark(a,b,c,d):return stroke(x+a,y+b,x+c,y+d,.85,13.62,.38)
    if name=="back":sym=mark(-1.4,0,1.2,2.4).union(mark(-1.4,0,1.2,-2.4))
    elif name=="power":sym=pin(5,.38,x,y,13.62).cut(pin(3.3,.5,x,y,13.6))
    elif name=="voice":
        sym=None
        for radius in (1.3,2.4,3.5,4.6):
            pts=[(x-2+radius*math.cos(math.radians(a)),y+radius*math.sin(math.radians(a))) for a in range(-60,61,8)]
            for a,b in zip(pts,pts[1:]):
                segment=stroke(*a,*b,.58,13.62,.38)
                sym=segment if sym is None else sym.union(segment)
    else:sym=mark(-1.3,-2.4,-1.3,2.4).union(mark(1.3,-2.4,1.3,2.4))
    add(name,cap.union(sym),"#ecece7")
for side,(x,y) in LED_XY.items():
    inner_x=math.copysign(5,x)
    top=top.cut(pin(2.8,2.5,x,y,12.5))
    guide=pin(2.8,4.26,x,y,9.).union(pin(4.,.55,x,y,12.35)).union(pin(2.45,.8,x,y,13.2))
    guide=guide.union(stroke(x,y,inner_x,-1.5,2.3,11.10,.6)).union(stroke(inner_x,-1.5,inner_x,-22.5,2.3,11.10,.6)).union(rect(2.3,2.8,1.2,inner_x,-14,11.7,.35))
    add("lightguide_"+side,guide,"#d9ece4",("X",180))
# Right clutch: face 0.2 mm below flank, with captive flange and body retention rails.
side=rect(.8,10.8,5.4,24.4,CLUTCH_Y,CLUTCH_Z-2.7,.35).union(rect(.6,13,7,23.8,CLUTCH_Y,CLUTCH_Z-3.5,.25)).union(rect(.75,3,3,23.725,CLUTCH_Y,CLUTCH_Z-1.5,.25))
top=top.cut(rect(3.,11.4,6.,24.4,CLUTCH_Y,CLUTCH_Z-3,.4)).cut(rect(1.35,13.6,7.6,23.8,CLUTCH_Y,CLUTCH_Z-3.8,.35))
for yy in (CLUTCH_Y-3.8,CLUTCH_Y+3.8):top=top.union(rect(3.4,1.3,6.4,20.75,yy,6.5,.3))
top=top.union(rect(1.,2.4,6.4,18.5,CLUTCH_Y,6.5,.3))
add("side_clutch",side,"#d8dbd5",("Y",90))
refs["side_switch"]=rect(3.5,6,6,20.75,CLUTCH_Y,CLUTCH_Z-3).union(rect(.8,3,3,22.9,CLUTCH_Y,CLUTCH_Z-1.5))
for i,(x,y) in enumerate([(-18,-53),(18,-53),(-18,53),(18,53)]):
    bottom=bottom.cut(rect(6.4,16.4,.55,x,y,0,3.))
    add("foot_"+str(i+1),rect(6,16,1.15,x,y,-.60,2.8),"#d5d6d2")
port=cq.Workplane("XZ").rect(4.6,3.).extrude(4).translate((0,74,3.6))
bottom=bottom.cut(port)
plug=rect(4.3,1.6,2.7,0,72.,2.25,.25).union(rect(6,.65,4.05,0,70.9,1.70,.25))
add("compass_port_plug",plug,"#dadbd6",("X",90))
# Shallow underside tongues for the optional rigid calibration pod.
# TPU fillers keep the base case closed; the same M2x8 nose screws retain either part.
for index,x in enumerate((-16.5,16.5),1):
    # Bridge the deeper tongue pocket into the floor so its screw boss stays
    # attached to the shell. The pocket is 0.15 mm deeper than the plain floor.
    bridge=rect(9.2,13.6,1.2,x,68.6,1.55,.9).intersect(rect(W,L,3,0,0,0,9))
    bottom=bottom.union(bridge)
    bottom=bottom.cut(rect(6.6,12.6,1.75,x,69.8,0,.8))
    bottom=bottom.cut(pin(2.4,SEAM+.1,x,68,0))
    filler=rect(6.3,12.2,1.55,x,69.8,.1,.7).intersect(rect(W-.4,L-.4,2,0,0,0,8.8)).cut(pin(4.5,2,x,68,0))
    add("pod_mount_plug_"+str(index),filler,"#dadbd6")

for x,y in SCREWS: bottom=bottom.cut(pin(5.4,H-SEAM,x,y,SEAM))
add("lower_shell",bottom)
add("upper_shell",top,"#fbfaf5",("X",180))
add("edge_marker_optional",rect(1.1,3.3,.25,-17.7,DISPLAY_Y,GLASS_TOP,.5),"#d6e7df")
carrier_solids=sorted(cq.importers.importStep(str(ROOT.parent/"hardware/carrier-assembled.step")).solids().vals(),key=lambda v:-v.Volume())
for i,solid in enumerate(carrier_solids):
    shape=cq.Workplane(obj=solid).translate((0,PCB_Y,PCB_Z));b=shape.val().BoundingBox()
    if i==0:name="expansion_pcb"
    elif b.zmax>PCB_Z+5:
        cx,cy=(b.xmin+b.xmax)/2,(b.ymin+b.ymax)/2
        name="switch_"+min(KEYS,key=lambda k:math.hypot(k[1]-cx,k[2]-cy))[0]
    else:name="carrier_part_"+str(i).zfill(2)
    refs[name]=shape
refs["usb_socket_reference"]=rect(5.5,9.3,3.0,20.15,USB_Y,7.3,.6).cut(rect(3.0,7.1,1.6,22.6,USB_Y,8.0,.3))
refs["glass_envelope"]=rect(GLASS_W,GLASS_L,1.2,0,DISPLAY_Y,GLASS_TOP-1.2,10)
refs["module_pcb"]=rect(MOD_W,MOD_L,1,0,DISPLAY_Y,PCB_BOTTOM,9)
refs["module_rear_keepout"]=rect(32,39,PCB_BOTTOM-(GLASS_TOP-MOD_H),0,DISPLAY_Y,GLASS_TOP-MOD_H,7)
def coupons():
    pilot=rect(24,10,6,0,0,0,1)
    for x,d in ((-7,1.6),(0,1.7),(7,1.8)):pilot=pilot.cut(pin(d,5.2,x,0,.8))
    return {"coupon_display":top.intersect(rect(50,56,9,0,DISPLAY_Y,5.7)),"coupon_key":top.intersect(rect(19,16,3,-10,-6,11.5)),"coupon_m2_pilots":pilot,"coupon_foot":bottom.intersect(rect(10,20,2.4,18,-53,0,1)),"ballast_tail_spacer":rect(34,28,3,0,0,0,1),"ballast_controls_spacer":brass_control.translate((0,-PCB_Y,-1.8))}
def print_shape(name,shape):
    if name in print_rot:
        axis,ang=print_rot[name];shape=shape.rotate((0,0,0),(1,0,0) if axis=="X" else (0,1,0),ang)
    if name in ("coupon_display","coupon_key"):shape=shape.rotate((0,0,0),(1,0,0),180)
    bb=shape.val().BoundingBox();return shape.translate((-(bb.xmin+bb.xmax)/2,-(bb.ymin+bb.ymax)/2,-bb.zmin))
def export():
    out=ROOT/"stl";out.mkdir(exist_ok=True)
    for path in out.glob("*.stl"):path.unlink()
    assy=cq.Assembly(name="handset_revB");volumes={}
    for name,shape in {**parts,**refs}.items():
        assert shape.val().isValid() and len(shape.solids().vals())==1,(name,len(shape.solids().vals()))
        col=colors.get(name,"#c5a262" if name.startswith("brass") else "#6b9182")
        assy.add(shape,name=name,color=cq.Color(*[int(col[i:i+2],16)/255 for i in (1,3,5)]));volumes[name]=round(shape.val().Volume()/1000,4)
    assy.export(str(ROOT/"handset.step"))
    for name,shape in {**parts,**coupons()}.items():
        assert len(shape.solids().vals())==1,(name,len(shape.solids().vals()))
        exporters.export(print_shape(name,shape),str(out/(name+".stl")),tolerance=.035,angularTolerance=.10)
    profiles=ROOT/"ballast";profiles.mkdir(exist_ok=True)
    for name in ("brass_controls","brass_tail"):
        centered=refs[name].translate((0,-(PCB_Y if name.endswith("controls") else BATTERY_Y),-1.8))
        face=centered.faces(">Z").translate((0,0,-(2 if name.endswith("controls") else 3)))
        exporters.export(face,str(profiles/(name+".dxf")))
    clashes=[];items=list({**parts,**refs}.items())
    for i,(n,a) in enumerate(items):
        aa=a.val().BoundingBox()
        for m,b in items[i+1:]:
            bb=b.val().BoundingBox()
            if any(getattr(aa,k+"max")<=getattr(bb,k+"min")+1e-5 or getattr(bb,k+"max")<=getattr(aa,k+"min")+1e-5 for k in "xyz"):continue
            vol=a.val().intersect(b.val()).Volume()
            if vol>.001:clashes.append((n,m,round(vol,4)))
    report={"revision":"B","dimensions_mm":[W,L,H],"with_feet_height_mm":H+.6,"volumes_cm3":volumes,"intersection_mm3":clashes,"physical_sample_measured":False,"ballast_mass_g":round(8.5*sum(v for n,v in volumes.items() if n.startswith("brass")),2)}
    (ROOT/"validation.json").write_text(json.dumps(report,indent=2)+"\n")
    assert not clashes,clashes
if __name__=="__main__":export()
