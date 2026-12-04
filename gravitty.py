#!/usr/bin/env python3
"""gravitty: a pixel-art animation for a color terminal.

The Moon circles a turning Earth, with clouds, city lights on the night side and an eclipse of each
kind on every lap.

Each terminal cell shows two stacked pixels (an upper half block with its own foreground and
background color), so an 80x24 terminal becomes an 80x46 canvas. A pixel is as wide as a cell and
half as tall, which is rarely exactly square, so the Earth and the Moon are drawn over fewer or
more rows until they are round on screen.

Keys: p pauses, + and - change speed, q quits.

Sizes, distances and speeds are chosen to look good, not to scale.

The Earth and Moon maps are reduced from public-domain NASA imagery: Blue Marble, Earth's City
Lights, and the Scientific Visualization Studio's CGI Moon Kit. tools/build_maps.py rebuilds them.
"""

import argparse
import base64
import fcntl
import functools
import math
import os
import random
import select
import signal
import struct
import sys
import termios
import time
import tty
import zlib

TAU = math.tau

# ------------------------------------------------------------------------------------ colors
#
# Pixel buffers are flat lists of colors packed as 0xRRGGBB, so comparing and copying them is
# cheap. Color math is done on (r, g, b) tuples and packed at the end.


def pack(rgb):
    r, g, b = rgb
    return (min(255, max(0, int(r))) << 16) | (min(255, max(0, int(g))) << 8) | min(255, max(0, int(b)))


def unpack(color):
    return (color >> 16, (color >> 8) & 255, color & 255)


def mix(a, b, t):
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t)


def scaled(rgb, k):
    return (rgb[0] * k, rgb[1] * k, rgb[2] * k)


def add_light(buf, i, r, g, b):
    """Add light to one pixel of a packed buffer, saturating at white."""
    c = buf[i]
    buf[i] = (
        (min(255, (c >> 16) + int(r)) << 16)
        | (min(255, ((c >> 8) & 255) + int(g)) << 8)
        | min(255, (c & 255) + int(b))
    )


# 4x4 ordered-dither thresholds in (0, 1), indexed by (y & 3) * 4 + (x & 3).
BAYER = tuple((v + 0.5) / 16 for v in (0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5))

BAND_COUNT = 6
# The light level at the middle of each band, from darkest to brightest.
PLANET_BANDS = (-0.16, -0.03, 0.09, 0.27, 0.52, 0.80)
# Bands are flat color; only the middle 1/BAND_EDGE of each step between them is dithered.
BAND_EDGE = 2.5


def band_of(intensity, dither, centers):
    """Pick one of six light bands, dithering where two bands meet so the step reads as texture."""
    if intensity <= centers[0]:
        return 0
    for band in range(1, BAND_COUNT):
        if intensity < centers[band]:
            lower = centers[band - 1]
            step = (intensity - lower) / (centers[band] - lower)
            return band - 1 + int(min(1.0, max(0.0, (step - 0.5) * BAND_EDGE + 0.5)) + dither)
    return BAND_COUNT - 1


# ----------------------------------------------------------------------------------- vectors
#
# World axes: x toward screen right, y up, z toward the viewer.


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def normalize(v):
    length = math.sqrt(dot(v, v))
    return (v[0] / length, v[1] / length, v[2] / length)


def blend(a, ka, b, kb):
    return (a[0] * ka + b[0] * kb, a[1] * ka + b[1] * kb, a[2] * ka + b[2] * kb)


# The viewer sits a little above the plane of the Moon's orbit, so the orbit shows as a flat
# ellipse: the Moon crosses in front of the Earth low and passes behind it high.
VIEW_TILT = math.radians(11)
E1 = (1.0, 0.0, 0.0)
E2 = (0.0, -math.sin(VIEW_TILT), math.cos(VIEW_TILT))
ORBIT_NORMAL = (0.0, math.cos(VIEW_TILT), math.sin(VIEW_TILT))


def in_orbit_plane(angle):
    """Unit vector in the orbit plane: 0 points at the viewer, a quarter turn at screen right."""
    return blend(E1, math.sin(angle), E2, math.cos(angle))


# The Sun stands off to the left, nearly in the orbit plane, so the Moon passes through the
# Earth's shadow on every lap and its own shadow sweeps the Earth half a lap later.
SUN = normalize(
    blend(in_orbit_plane(math.radians(285)), math.cos(math.radians(5)), ORBIT_NORMAL, math.sin(math.radians(5)))
)
EARTH_AXIS = normalize(
    blend(ORBIT_NORMAL, math.cos(math.radians(23.4)), in_orbit_plane(math.radians(65)), math.sin(math.radians(23.4)))
)

DAY_SECONDS = 40.0      # one turn of the Earth
MOON_SECONDS = 28.0     # one lap of the Moon
MOON_START = math.radians(235)
CLOUD_DRIFT = 1.1       # clouds turn slightly faster than the ground and so drift east
# The hurricane that the h key shows: off the northeast coast of the United States, drawn about
# twice the size of a large real storm so that its eye and rain bands show at this resolution.
HURRICANE_LAT, HURRICANE_LON = 38.0, -68.0   # degrees, west negative
HURRICANE_RADIUS = 14.0  # degrees of arc from the eye to the edge of its cloud
HURRICANE_EYE = 1.0      # degrees of arc from the center of the eye to its wall, at least most of a pixel's height
HURRICANE_TURN = 20.0    # seconds for one turn of the storm

# -------------------------------------------------------------------------------------- maps

MAP_W, MAP_H = 192, 96
MOON_W, MOON_H = 96, 48

# Terrain classes held in the low four bits of each Earth map value.
DEEP, SEA, COAST, FOREST, GRASS, DRY, ROCK, SAND, ICE = range(9)

# generated maps: begin (written by tools/build_maps.py)
_EARTH_SURFACE = (
    "c-rk-+j^rm5DudQzAZ>_y#Xih|Aw7|BqR_v#x&i2UG2uPi4p&tM>EpL$EndYn+tJ#{Jx`kVH}(A=b)GH0akD!jT!"
    "+vMAgW=UW7E^8syDDIokFXMk3>>a^ZygdU&zM5L?0AY<r`BG!o!qwBf~O&=$fASa{jO3aWf{PlV^-(}ZB?1)*7EE"
    "fQgGEg(6&14{UG17BW)EpgJrq6pI;nv9Vz!>5^yOlZLvXz>%lZo%$@N9Aft^}$<jI00-}T3AfdQGA9e<&flZ#J6O"
    "uH`?H^_@7|q>_r<OJE#u30m?F5v5>B^vO$jB8X5RoL)2V+)%vEP(5ohM<aHkiG!e51UyUUrZP`$n7a&ipz&Eh5)U"
    "|JISp7*0v!RUE0Y1LdS}uwl0Q5#yX}-d@z#>PQN0>n$G%3)HK3VoZ@;$XhUv(=h_sZM>aSK|8iEq|}Z_M5<E~QCm"
    "!&hA*TPcV%1ZI##nGB6aEY>KGuW0{P(Un&8KRlll5L5;Xhtda!a6-$?teTszC>p{Mm1f3YBm~XRL?H+gr8lmpaO@"
    "%_CsV3k@go%!c$Ium8yX138rSkA);Db;57cJtkdJJ{TU$$pN|u$!F4h#i5WvhQ^nI^X?Fr#I^(V5__6I``{Ez%eH"
    ">5`tGZ6ok7D<Q->I7aCswcic@(e^S!v`S%)bkNgFYk6$i7fzBM4JgAmq+3fM4td;*ub_AF*fD7kaz|9Yp?hp^nG0"
    "d2S*)$cw!Ks?VVMsZS@XQAUWeeN{B5He(o$|&eSW{3-{k6K<l6hB)|p0hcHRZDS8BJ;$8g;KP>o3Hz5VbmBBXgDi"
    "Y972z+9fmd!`+ULh#*l*GTd(JVl+cMA%D-!p6Y>Gmet3$Z{5sO82uVJ|U`7!R4+_cAYne}cboDJjaSh;xy6boYx2"
    "$4B)w5;C4d0xGFfKh2*+tV037audzyFwi*X@WbL9gqVKI@q|9;dc?m@P;w2<o;JI+XDvJk)RHRp_^z90hrZLzXaO"
    "$z?jC_tprqH*D4oWyJrV~5{M!J(&bSu|=zcby;@E>p>#3`QentZLf8PsU6=S@UH$Fsnd_)XR954H=02chUJaoG@B"
    "0?vc$Pf4o=UChoRqA&MXgVPDC_scyHq2}n=rOa(2O_7{#S(bsT4Wsq4~vFFOBX==25rm+COM)8f(ElwVXfXJpy?d"
    "z&P3pu{6K)y3^W_~k@G~#N&;p0f)`bA6e?-W;bjaGFnO<0k3$aUn2F>x`e|aH$Q0D!OWH#OOf%hupi%WTi0<Hg3K"
    "Lh%Kqwza0&aw#K9^J>72c7NM+1JLXhE*qXs?aagZGRdRhf`5Ac{x;yURM{e%F0Yj+B3P9g2xGhgTCcg;%(mXj@A^"
    "f|WQv$a}s_e<8j(aY_KhtrwP%Yyfz_H-3<b$Pkg6Gcg~3V7+`@-90<+2R9L7Bmh`*LhM0Ej%pSGzh@6Y?3T}MfRE"
    "~=DR^_x>86+93;#7jw|9hoM>*0!cS`uDse^|rYSJBlzkA;`-~m48JK{%k_FmLmdk=zgMB(Da2)d2TAHoxZ-+}%`_"
    "{_rlz-ma2&U+F7+Q3BW&rYCucr$|cUlKC^>L!W<fH(&c=3t2b2z4AsPuAQn_^n3t)-w1W^ej>QRrU*pyCn(+M{4B"
    "Q8hd8{)45Rpk^LRgFpdNK;$;Em9o{%Uj3a9L;E|Mp1V99l*0UwhE0Tvlex?Va@{yD1P~s=*C*A#<-N0bIza#G*!="
    "InSC*l#{FfxZFkz*P<7+d^j`A_(cK%<9P{AmbiPP7MU?x&78_Iav)1@|xeW$<aJrQ}I^Lf;>PkL+drW)i5xXjzx;"
    "UwHAm9fmI()CJ}1^#VUGom?aUIDI-*Ql#ZM2>>N+?v6EQKEi#jj$}F=$2gDQqr4mKIF3Q%2Xyi#FrO0%UT>1anrV"
    "&H!Rd-9<Iuz%)SsC=K4vwC*k3`<j1Qo{VGII7V?`6WJ1y`r2ur0xX(z$`oq{d_G3+3$4>h!I{(Nq{(ALM;GGS-|N"
    "WjRE$|6CmpH!I%nH{f=IGvW9=bZ{P7{CaO1{~`~>hsB*`|y$P>}1C8_Ire{F3^Pbh5iP0G*qx$$hP}aR$C!Jp~Kd"
    "}i9Adjp25cfgGc~1X&AWVIU;u$|J}Q6JuvkSCb)tC$|Su5UX63LMamYh;LpsV`^tzRo_J60-VeM8uxUBtL}9OJVg"
    "To1QdQ)&4d{I*`h@=$>{kw-37|ZSYsGO%26|J-dy4>cXFVk&JnLV`n6CMCPJfVqVNCEts1x|9nrn2dbX-C}SWn7Y"
    "9-eg>*?C&K=YU$P<d0DW89(MIg4h7p_|&ENV*#AkfLU8%Z|NwjDO;vxHs<seU45IiQ#i=jR7=vcOHb+5bp*sZyND"
    "TfJ36tz6*@N(S3{D<9ugyBv2LRq*gc2$PAZ#H1G|cVNCCM8=$up)>XAJoAaAEE!)Dqa@tXxdTXCxPz=aKAnUPk4B"
    "xCP3m86n@NW!|5&-s4YqKqYLuG__86*Qo(B|u7D8kev!O{}Jd3jv;uaaBYnTUd3tp<9ZneXL_ru(=j~tSii^I$vi"
    "H6Cf=fQ}hyawCr^+xJm3+f<Mp!SMMkY7M2xQYw3if8p-A}0f=v^wJ1~BfTO$$HJ?YW?lk<O3TFUn1f*hcQ3xdEH#"
    "N7O)sj=WI%v?96tD|gl@WVY@ugvbpVfj1JrZxsqo@>%;jvN-O>9&)SB2tgkyyiSG|LM4Qu%}@**7yJ!cPo<i;^MG"
    ")pncfb}PAgFD~otJs==-SRw&I1+U3QH~6JBEE)C=oX|w(#^qBOT&?OUNpF^}h178W5dtJ8dADCmS6Pc)>8EQ#4l-"
    "!O(f^AMX}Ai%+2W`A?rtSox`U~ctl*h930oV2_Y_rvtAZKjyOqxD9{d!Hlcs5@#yuk-wJ}v}`d_u2;awf;-uMIfX"
    "0<~Dj^t&bg-i>Au;&7<3jx-ch4;>x$M~(J4cQI~t<{k#QeYJ?Eeprhyh{L36fL%gJi>3JG)0>xbl7~L4wQf!fV@G"
    "bvW)v}0;~{_dY|smdOj>*SO(nxJ_MiW<f0tkZo`I)ot>8_>Y^$ZI@}}pyq=F8I(-;_P#tN5nNS^F)(GzrApB4G=e"
    "g@1?hS<2zKEZnU?Sfm{)K?I`7fPX>Z|KsJ@yRpZL0I%osLz81MIgpslME=wcgvXa00(cJEY)QGy-8C)dy1(`k0rF"
    "_=5nWo;DYF&{XK_4={7}_(L6p48CoH{;BIi7-sVRq37IUS+<oOO0!I%KWsiZ{^kw*-9RgIe+YgeK)=?2?ug$;wn+"
    "x(+ZR=f<~;kA%r`rC1QX}1FE+8_G9aYS8~jIia_r;R2e}`Y^Ucc*=xjrkWPk;Hb(R3Z{{sAT8{n6FL<Ey6YhFaoY"
    "5w!(+!r+B45!MY0RR`mkLLJeM{vqo=v$Rhx;bQ1KX_a!U-R&q0^Vq<s<`|1<0lEox&KCIgLm8p{{JiiHCdd?9&Vv"
    "s^)DT`dy8`%+9eTI{~iHvrf;E-^jjZzd}sky!Eb(E^I3)LhyBmx2K3Lczxi(vP&?1L+7(}3Y_2EZ#I~+xbrLsE(X"
    "w-0`{#<UYX$>sj%3!^SwGxYJ^BcIE-^b}4BL~%&AC*tJSZBEitcZI-h&-Lm4}4`H}W&Y^6R#`+8o_bwmPp^;oc7Z"
    "?UC$!+-k=@VfQHL_GE5(y7n;RpgdlZrmLTzegV*_vDu8i12~Dd5I6E5!@r!B`Wfuyqjyms6Yus&>yKc+B_m(qJ}1"
    "j?`;W2yws848?!u_@Uw_7*@n`%Q|A+B6&;;X8"
)
_EARTH_CLOUDS = (
    "c-rk-*>;2=4E6H=AKlIfm_QQ3X6-rh)H;gUmrFd3cfIRf?|Rp}-t~-y&-%NE(R06WEd<Q5KF$C>FBhN2L9hSb_F1"
    "SYWv}n1V_fotcZC76!nF)p{r-YsD!xzKiYR`(XjdMS$UixNv~8~`kbT)ZVBC%|4TW+MivhbixaqGqZP9<)derjuu"
    "PHT!{*wi+ab+8*`v&yTA0J6n%MYfXA}K(ANRd@&8cbzv0jgTR%i1aU7k`J!g(P(tdc`+}>4d<x<`CRGz;L+I6<Dm"
    "jqJp5CsMvn$nU}fb@75qs0Vzq?v=q-bO~22KERVM32A2Im*!W(_=8Z~H2;R^S=EacAzL`oIYA0bS#LUEH48O@3dH"
    "SqfQp6#lp<UFVq96KgRemCY!I?3X6dOv-oT_(i%Lve(DAoI6z*&$C=_Om$Olc)=dD&&I2OSEqN}NWXtF)Ia%n@J&"
    "OJxN{jJpm8u)I-zK4oE%2;%0QYN(hN0tFVeI0F4Sg5>NJ+PWWd%M~_T(GMxFSp>pa#BZV>awK&3q`M?LqY{U(kd%"
    "ZCE#qt)?6EwJhsWtft}t<%xUq$SO|q$jBG&uKyl9~NR#ie`oA^KPSS$T2f+*E5#tR?nxTJR8V?I|M&`P^rh0ERI_"
    "CPTeH{0OD69VG+L-<E=-yfC!9qBzm0R&C!#yh|9)mbKV5~SQ;UiUyCs*81J12`gX#0X^Gt8%&om9DrJI}TQ(U?$d"
    "IJ?wZ2M1ozjFnH$&8EHzuY?cIus7JNwxF8^tqT#Y9n<p-77WSm$K5ddhISDb2fLQ3xw-6vpeu|LYhceKCTA$}a1q"
    "PK;chohtSB#K<&|bP$NJN-=z-9rfDv&7g6h;Emh5j<zy@+8c03f$nW=?HMbs)T6xhEv6JatM2V!~7Yqn<N!f?FBb"
    "KkSbRx6ls<qgNFO_ON_x$T<{VMctYqR29mS!rX<y9Wb!6(F1J{4q5+)x`U`Mh2qdf%x2TYD!MGVW4BNq8uA{0S*;"
    "yxQymrvQe$>DlnU^u&jCy+1kjGd#`Q@f4#b$itZ_;+m}v4{Xk$?ftp#|H<iEv{jFT!XV*=ea*wc7;CGJ79S9Xh@t"
    "*77K3i&NJY-GG=_20(vc)N)Gdk{h)FQ+BhYQ3ks*bWsnCOR<f$@@_dv6Qu^B_4)ap)TSVAlTRxfuLW3uX}^<$ZV6"
    "+q(Zo!p0YAfF8u+2Wb5^1E5MiZlVPJgfMW!d)c7Ng(X1`68vI6NshE92K02V-Ae2qf80kv5%*L=&jBf=pIAC}In`"
    "*7$Ck7&}AkuU}Xq^mNb3E##BneztA!TcXHL!_Ih)|+2Mjhlq;d8HLu?EKAF(F?<jIY@<%?o~im+&)h_Gph(7~~V7"
    "RfCK;=sZv>mq;L(L4VRapW1PR(F!SvaTB#(avFA3V0`Mj5t-x}=hpnbHij)k7&6O-{uWJ7f~fq)jK4|Z@VNNg_a0"
    "*59i&k&9D=XwK@*{8xCe^@#zkR+Jz4sBFcH2a-WpTxu2t+=Cp0mB!H=v_S}eiND?4e*OEVwz9%IlC0&eJ+Z1aKNy"
    "GxF7$5d4zU!nW!8~`HUmfX@75&}cl$2I1T0Pf;|f4wsQO0;wM1|yONmYZMR8CBG6<g+gTW$NXMQDyC~z>u1tlE|{"
    "8!jpg-v;`i@VD&WIN#;QK5bn0{IIReEvg3I2g1U}(y=(9K0g9IuoB"
)
_MOON_ALBEDO = (
    "c-qBS32p;12sH5jKet(o84i21Nu_S3DoNwvnBj1l|M3y|J0wY9Ql9kj-XVEtcVp^&;#~v$F1UP|wjMs)mSRbs&?2"
    "|l`$!nHo;z+nk)k4x>p@Ekj+U`UKL4V<umO|6l!romz?T#LFr*8V=Btt^J{S<`jR5>_6!;qO!ODh$#-z-Y4+kCa+"
    "GAk-!BXKyznz_ckB<gmxylLZ6&~<u2HnF$Fa+#+tw=|&M17i%ExgCUi2(>fJYkC(4tm?+kK{dPmGTTemtYnV6_?|"
    "~yb-D%re0Li8R)X_vZb2|6>@`b#<)w78hhoEr&6U<T!0L<M$z#?x#EW~kj49^N0=2aVmHH9XQros=Dg;nT~b7bn!"
    "?ahyZEG9rpsEaF!&A?<x^pPT5R!Iu*sDcQ8Z+_o1Q~Nvk~n&Xg>r)XB$@%$n>4@mw|%PjqKGYvivCqr|nw11f>F!"
    "P1}P{sL8b+wFta|&CLDq5+-PLShRkA@=7B#2<qlk{-eB3Bh9Jl;6|b8VFIXu!1yJMikzCDcW!(&YE!GTIXCKJQ_G"
    "n8rYz>D0W~`la<tuln*I{hP78$Q_y7?rO&v$%XWQ!WapEIQr8|EO6@l#qb>#7Ki?_Xyv_H+c%~1i4Pc|7bTkx)Hw"
    "yI!qgo{>ISy1SPw$OCTCwF67LjIgZb8@DKu=O@1Bz)=C)IshYEMOsot%^c^`ZX9Q{n{MELVQ>T&I{V4)DFv1on<U"
    "o%6BiXHi^?Hm3#HfHdO2thr1wNvBW1{vmHy*+Rm5F^!gfmI=R2TfT!Jv-@XPvy||w4ayv`Uf|G3JcuD#2e;wO(xb"
    "t>W6ffVLHG_LnUC(avCO_1eA6N"
)
# generated maps: end


def _unblob(text):
    return zlib.decompress(base64.b85decode(text))


def _doubled(values, width, height):
    """Store each row twice, so a rotated lookup can read row[u + shift] without wrapping."""
    out = []
    for row in range(height):
        line = values[row * width:(row + 1) * width]
        out += line + line
    return out


@functools.lru_cache(maxsize=None)
def earth_maps():
    """Earth surface and cloud maps as doubled-row lists.

    A surface value holds terrain in bits 0-3, city-light level in bits 4-5 and a twinkle phase
    in bits 6-7. Cloud values (0 clear, 1 thin, 2 thick) are pre-multiplied to index the color
    table directly.
    """
    rng = random.Random(4)
    surface = [code | (rng.randrange(4) << 6) if code >> 4 else code for code in _unblob(_EARTH_SURFACE)]
    clouds = [cloud * CLOUD_STRIDE for cloud in _unblob(_EARTH_CLOUDS)]
    return _doubled(surface, MAP_W, MAP_H), _doubled(clouds, MAP_W, MAP_H)


@functools.lru_cache(maxsize=None)
def moon_map():
    """Moon albedo, 0 (the dark maria) to 3 (bright crater rays), as a doubled-row list."""
    return _doubled(list(_unblob(_MOON_ALBEDO)), MOON_W, MOON_H)


# ------------------------------------------------------------------------------ Earth colors

TERRAIN_RGB = (
    (12, 42, 120),    # deep ocean
    (20, 80, 168),    # sea
    (44, 134, 216),   # coastal water
    (31, 122, 60),    # forest
    (134, 191, 78),   # grassland
    (196, 154, 92),   # dry land
    (150, 121, 92),   # rock
    (236, 202, 130),  # sand
    (246, 249, 255),  # ice
)
TERRAIN_NIGHT_RGB = (
    (5, 9, 27), (6, 11, 31), (8, 14, 37),
    (12, 18, 35), (13, 20, 36), (15, 19, 36), (14, 18, 35), (17, 20, 37), (27, 35, 60),
)
CLOUD_RGB = (255, 255, 255)
CLOUD_NIGHT_RGB = (30, 36, 60)
# How each sunlit band treats a color: gain, tint and tint weight. Band 0 is night and has its
# own colors. Band 2 sits on the day-night line and carries the warm sunset tint.
BAND_LOOK = (
    None,
    (0.30, (52, 30, 96), 0.28),
    (0.56, (226, 104, 76), 0.15),
    (0.78, (36, 56, 150), 0.08),
    (0.97, (0, 0, 0), 0.0),
    (1.12, (255, 246, 220), 0.10),
)
# Atmosphere seen edge-on tints the limb; index 0 of RIM_WEIGHT is the middle of the disc.
AIR_RGB = ((10, 16, 44), (96, 60, 150), (255, 150, 110), (124, 190, 255), (124, 190, 255), (124, 190, 255))
RIM_WEIGHT = (0.0, 0.2, 0.42)
# City lights by level (1 town, 2 city), four twinkle states each. Towns blink out in one state,
# which keeps crowded regions looking like scattered points.
LIGHT_RGB = (
    None,
    ((170, 116, 52), (120, 80, 36), None, (200, 140, 64)),
    ((255, 236, 170), (255, 214, 130), (255, 250, 220), (236, 190, 110)),
)
GLINT = (pack((150, 205, 255)), pack((214, 240, 255)), pack((255, 255, 255)))

SURFACE_CODES = 256
CLOUD_STRIDE = SURFACE_CODES
BAND_STRIDE = 3 * CLOUD_STRIDE


def sunlit(rgb, night_rgb, band):
    if band == 0:
        return night_rgb
    gain, tint, weight = BAND_LOOK[band]
    return mix(scaled(rgb, gain), tint, weight)


@functools.lru_cache(maxsize=None)
def earth_color(rim, band, cloud, terrain, light, twinkle):
    rgb = sunlit(TERRAIN_RGB[terrain], TERRAIN_NIGHT_RGB[terrain], band)
    glow = LIGHT_RGB[light][twinkle] if light and band < 2 else None
    if glow:
        rgb = glow if band == 0 else mix(rgb, glow, 0.5)
    if cloud:
        veil = sunlit(CLOUD_RGB, CLOUD_NIGHT_RGB, band)
        rgb = veil if cloud == 2 else mix(rgb, veil, 0.5)
    if rim:
        rgb = mix(rgb, AIR_RGB[band], RIM_WEIGHT[rim])
    return pack(rgb)


@functools.lru_cache(maxsize=None)
def earth_tables():
    """One color table per twinkle step, indexed by rim, light band, cloud and surface value."""
    tables = []
    for step in range(4):
        table = [0] * (3 * BAND_COUNT * BAND_STRIDE)
        for rim in range(3):
            for band in range(BAND_COUNT):
                for cloud in range(3):
                    start = (rim * BAND_COUNT + band) * BAND_STRIDE + cloud * CLOUD_STRIDE
                    for code in range(SURFACE_CODES):
                        terrain, light, phase = code & 15, (code >> 4) & 3, code >> 6
                        if terrain <= ICE and light < 3:
                            table[start + code] = earth_color(rim, band, cloud, terrain, light, (phase + step) & 3)
        tables.append(table)
    return tables


class Hurricane:
    """A hurricane fixed to the ground, as it looks from orbit: round, with rain bands that turn counterclockwise.

    Around a clear eye lies a solid disc of cloud, the dense overcast, inside a halo of thinner
    cloud that narrow rain bands curl through, one of them long. Points are given by their
    offset from the eye in radians of arc, east and north. Seen from above, the bands trail
    clockwise outward and the whole pattern turns counterclockwise, the way storms north of the
    equator do.
    """

    OVERCAST = 0.42   # the dense overcast reaches this share of the radius, give or take its ragged edge
    BANDS = 4         # narrow rain bands in the halo
    TAIL = 1.0        # how strongly one of them stands out, as the long band of a real storm does
    WIND = 2.2        # how tightly the bands wind: radians of turn per unit of log distance
    CLEAR = 1.3       # ordinary clouds are cleared out to this many radii, so the storm stands apart
    THICK, THIN = 0.35, -0.9  # pattern values in the halo above which the cloud is thick, or thin

    def __init__(self, seed):
        self.lat, self.lon = math.radians(HURRICANE_LAT), math.radians(HURRICANE_LON)
        self.radius = math.radians(HURRICANE_RADIUS)
        self.reach = self.radius * self.CLEAR
        self.noise = ValueNoise(seed + 11)

    def _texture(self, rho, angle):
        """Ragged cloud texture, 0 to 1, in coordinates that turn with the storm."""
        return self.noise.fbm(4 + 3 * rho * math.cos(angle), 4 + 3 * rho * math.sin(angle), 3)

    def eye(self, pixel):
        """The eye's radius and the eyewall's width, each kept to about a pixel at least."""
        return max(math.radians(HURRICANE_EYE), 0.8 * pixel), max(0.12 * self.radius, pixel)

    def cloud(self, east, north, t, pixel):
        """The storm's cloud at a point: 0 clear, 1 thin, 2 thick.

        `t` is the scene time in seconds and `pixel` the arc one pixel spans, which keeps the
        eye and the eyewall about a pixel wide at least on a small globe.
        """
        r = math.hypot(east, north)
        eye, wall = self.eye(pixel)
        if r < eye:
            return 0
        if r < eye + wall:
            return 2
        rho = r / self.radius
        bearing = math.atan2(north, east)
        turn = TAU * t / HURRICANE_TURN
        rough = self._texture(rho, bearing - turn)
        if rho > 0.9 + 0.5 * (rough - 0.5):
            return 0
        if rho < self.OVERCAST + 0.12 * (rough - 0.5):
            return 2
        spiral = bearing + self.WIND * math.log(rho) - turn
        band = math.cos(self.BANDS * spiral) + self.TAIL * math.cos(spiral)
        value = band + 1.2 * (rough - 0.5) - 1.6 * (rho - self.OVERCAST)
        return 2 if value > self.THICK else 1 if value > self.THIN else 0


class Globe:
    """The Earth as a sphere rasterized once.

    Normals, map coordinates and light bands depend only on the pixel grid, so they are worked
    out up front. Coloring a frame is then one table lookup per pixel.

    `radius` counts pixel widths. A pixel is `aspect` times taller than wide, so the disc covers
    2 * radius columns and 2 * radius / aspect rows.
    """

    def __init__(self, radius, axis, light, aspect=1.0):
        self.radius = radius
        self.light = light
        self.aspect = aspect
        ax, ay, az = axis
        lx, ly, lz = light
        # Longitude zero starts out facing the viewer, with east toward screen right.
        zx, zy, zz = normalize((-ax * az, -ay * az, 1 - az * az))
        xx, xy, xz = cross(axis, (zx, zy, zz))
        hx, hy, hz = normalize((lx, ly, lz + 1))
        self.spans = []        # (row offset, first column offset, first pixel number, pixel count)
        self.map_index = []    # where each pixel reads the doubled maps, before rotation
        self.intensity = []    # sunlight on each pixel, -1 to 1
        self.dither = []
        self.rim = []          # 0 to 2: how much atmosphere the line of sight crosses
        self.table_index = []  # the rim and light-band part of each pixel's color-table index
        self.normals = []
        self.lats, self.lons = [], []  # each pixel's latitude and longitude before rotation, radians
        self.glints = []       # (pixel number, strength) where open water can mirror the Sun
        r = radius
        rows = math.ceil(r / aspect)
        for oy in range(-rows, rows):
            dy = (oy + 0.5) * aspect
            columns = [ox for ox in range(-r, r) if (ox + 0.5) ** 2 + dy * dy <= r * r]
            if not columns:
                continue
            self.spans.append((oy, columns[0], len(self.map_index), len(columns)))
            for ox in columns:
                nx, ny = (ox + 0.5) / r, -dy / r
                nz = math.sqrt(max(0.0, 1 - nx * nx - ny * ny))
                lat = math.asin(max(-1.0, min(1.0, nx * ax + ny * ay + nz * az)))
                lon = math.atan2(nx * xx + ny * xy + nz * xz, nx * zx + ny * zy + nz * zz)
                v = min(MAP_H - 1, int((0.5 - lat / math.pi) * MAP_H))
                u = int((lon / TAU + 0.5) * MAP_W) % MAP_W
                dither = BAYER[(oy & 3) * 4 + (ox & 3)]
                intensity = nx * lx + ny * ly + nz * lz
                rim = min(2, int((1 - nz) ** 2.4 * 2.7 + dither * 0.8))
                shine = max(0.0, nx * hx + ny * hy + nz * hz) ** 140
                if shine > 0.1:
                    self.glints.append((len(self.map_index), shine))
                self.map_index.append(v * 2 * MAP_W + u)
                self.intensity.append(intensity)
                self.dither.append(dither)
                self.rim.append(rim)
                self.table_index.append((rim * BAND_COUNT + band_of(intensity, dither, PLANET_BANDS)) * BAND_STRIDE)
                self.normals.append((nx, ny, nz))
                self.lats.append(lat)
                self.lons.append(lon)
        self.colors = []
        self.slices = []
        self.halo = []
        self._shown = None
        self._plain = []        # the colors without the hurricane
        self._lookup = None     # (color table, table indexes, surface shift) behind _plain
        self._storm_band = None  # (storm, pixels within its reach in latitude)
        self._storm_points = None  # (storm, column shift, points)

    def place(self, width, height, cx, cy):
        """Fix where the globe sits on a canvas and precompute what drawing it needs."""
        self.slices = []  # (buffer start, first pixel number, count), clipped to the canvas
        for oy, ox, first, count in self.spans:
            y = cy + oy
            lo, hi = max(0, cx + ox), min(width, cx + ox + count)
            if 0 <= y < height and lo < hi:
                self.slices.append((y * width + lo, first + lo - (cx + ox), hi - lo))
        # A thin glow of scattered sunlight hugs the sunlit limb and reddens toward the night side.
        self.halo = []  # (buffer index, r, g, b, strength)
        r = self.radius
        lx, ly, _ = self.light
        depth = max(1.6, r * 0.1)
        reach = r + math.ceil(depth)
        rows = math.ceil(reach / self.aspect)
        for oy in range(-rows, rows):
            for ox in range(-reach, reach):
                dx, dy = ox + 0.5, (oy + 0.5) * self.aspect
                distance = math.hypot(dx, dy)
                x, y = cx + ox, cy + oy
                if not (r < distance < r + depth and 0 <= x < width and 0 <= y < height):
                    continue
                sun = (dx * lx - dy * ly) / distance
                strength = (1 - (distance - r) / depth) ** 1.5 * max(0.0, min(1.0, sun * 1.4 + 0.45)) * 0.85
                if strength >= 0.03:
                    rgb = mix((255, 138, 96), (96, 172, 255), max(0.0, min(1.0, sun * 2.5 + 0.35)))
                    self.halo.append((y * width + x, *rgb, strength))

    def render(self, spin, tick, shadow=None, storm=None, t=0.0):
        """Recolor the globe for a rotation angle.

        `shadow` is the Moon's (x, y, z, radius) relative to the globe's center when its shadow
        may fall on the globe. `storm` is a Hurricane to draw at scene time `t`, or None.
        """
        surface_shift = MAP_W - int(spin / TAU * MAP_W) % MAP_W
        cloud_shift = MAP_W - int(spin * CLOUD_DRIFT / TAU * MAP_W) % MAP_W
        shown = (surface_shift, cloud_shift, tick & 3, shadow)
        if shown != self._shown:
            self._shown = shown
            table = earth_tables()[tick & 3]
            surface, clouds = earth_maps()
            index = self.table_index if shadow is None else self._shadowed(shadow)
            self._lookup = (table, index, surface_shift)
            self._plain = colors = [
                table[k + clouds[m + cloud_shift] + surface[m + surface_shift]] for k, m in zip(index, self.map_index)
            ]
            for i, shine in self.glints:
                m = self.map_index[i]
                in_daylight = index[i] // BAND_STRIDE % BAND_COUNT >= 3
                if in_daylight and surface[m + surface_shift] <= COAST and not clouds[m + cloud_shift]:
                    # A solid core, thinning into scattered glitter that reshuffles on every tick.
                    sparkle = shine + ((i * 37 + tick * 11) & 15) / 36
                    if sparkle > 0.45:
                        colors[i] = GLINT[2 if sparkle > 0.95 else 1 if sparkle > 0.62 else 0]
        if storm is None:
            self.colors = self._plain
            return
        # The storm's pixels take its cloud in place of the cloud map's; it turns at every frame.
        table, index, surface_shift = self._lookup
        surface = earth_maps()[0]
        pixel = max(1.0, self.aspect) / self.radius  # the longer side of a pixel, as an arc
        points = self.storm_points(spin, storm)
        # Toward the edge of the disc a pixel spans more arc than the eye, so the eye could fall
        # between pixels: the pixel nearest it is always clear.
        nearest = min(points, key=lambda p: p[1] * p[1] + p[2] * p[2], default=None)
        if nearest is not None and math.hypot(nearest[1], nearest[2]) >= sum(storm.eye(pixel)):
            nearest = None
        self.colors = colors = self._plain[:]
        for point in points:
            i, east, north = point
            cloud = 0 if point is nearest else storm.cloud(east, north, t, pixel)
            colors[i] = table[index[i] + cloud * CLOUD_STRIDE + surface[self.map_index[i] + surface_shift]]

    def storm_points(self, spin, storm):
        """The pixels within the storm's reach at a rotation angle: (pixel number, east, north).

        East and north are the pixel's offset from the eye in radians of arc. The storm moves
        with the ground, a whole map column at a time, so it keeps to its patch of ocean.
        """
        if self._storm_band is None or self._storm_band[0] is not storm:
            band = [i for i, lat in enumerate(self.lats) if abs(lat - storm.lat) <= storm.reach]
            self._storm_band = (storm, band)
        column = int(spin / TAU * MAP_W) % MAP_W
        cached = self._storm_points
        if cached and cached[0] is storm and cached[1] == column:
            return cached[2]
        ground = column * TAU / MAP_W
        reach = storm.reach * storm.reach
        points = []
        for i in self._storm_band[1]:
            lat = self.lats[i]
            east = ((self.lons[i] - ground - storm.lon + math.pi) % TAU - math.pi) * math.cos(lat)
            north = lat - storm.lat
            if east * east + north * north <= reach:
                points.append((i, east, north))
        self._storm_points = (storm, column, points)
        return points

    def _shadowed(self, shadow):
        """Color-table indexes with the Moon's shadow darkening the sunlit side."""
        mx, my, mz, moon_radius = shadow
        lx, ly, lz = self.light
        r = self.radius
        inner, outer = moon_radius * 0.45, moon_radius * 1.3
        index = self.table_index[:]
        for i, (nx, ny, nz) in enumerate(self.normals):
            sun = self.intensity[i]
            if sun <= PLANET_BANDS[0]:
                continue
            dx, dy, dz = mx - nx * r, my - ny * r, mz - nz * r
            along = dx * lx + dy * ly + dz * lz
            if along <= 0:
                continue
            off_axis = math.sqrt(max(0.0, dx * dx + dy * dy + dz * dz - along * along))
            if off_axis < outer:
                k = max(0.0, (off_axis - inner) / (outer - inner))
                dimmed = sun * k + PLANET_BANDS[0] * (1 - k)
                index[i] = (self.rim[i] * BAND_COUNT + band_of(dimmed, self.dither[i], PLANET_BANDS)) * BAND_STRIDE
        return index

    def draw(self, buf):
        colors = self.colors
        for start, first, count in self.slices:
            buf[start:start + count] = colors[first:first + count]
        for i, r, g, b, strength in self.halo:
            c = buf[i]
            cr, cg, cb = c >> 16, (c >> 8) & 255, c & 255
            buf[i] = (
                (int(cr + max(0.0, r - cr) * strength) << 16)
                | (int(cg + max(0.0, g - cg) * strength) << 8)
                | int(cb + max(0.0, b - cb) * strength)
            )


# -------------------------------------------------------------------------------------- Moon

MOON_RGB = ((96, 98, 118), (134, 134, 150), (196, 192, 180), (240, 238, 226))
MOON_GAIN = (0.0, 0.22, 0.50, 0.76, 0.94, 1.06)
EARTHSHINE_RGB = (5, 8, 18)


@functools.lru_cache(maxsize=None)
def moon_table():
    """Moon colors indexed by eclipse depth (0 none to 3 total), light band and albedo."""
    table = []
    for depth in range(4):
        for band in range(BAND_COUNT):
            for rgb in MOON_RGB:
                if band == 0:
                    color = mix(EARTHSHINE_RGB, rgb, 0.07)
                else:
                    color = mix(scaled(rgb, MOON_GAIN[band]), (24, 30, 70), 0.14 if band < 3 else 0.0)
                    if depth:
                        # Only sunlight bent red through the Earth's air reaches an eclipsed Moon.
                        ember = scaled((rgb[0] * 0.56, rgb[1] * 0.17, rgb[2] * 0.10), 0.45 + 0.55 * MOON_GAIN[band])
                        color = mix(color, ember, (0.45, 0.8, 1.0)[depth - 1])
                table.append(pack(color))
    return table


class Moon:
    """The Moon as a small sphere that keeps one face turned toward the Earth."""

    def __init__(self, radius, light, aspect=1.0):
        self.radius = radius
        self.light = light
        self.pixels = []  # (column, row, map index, band * 4, dither, nx, ny, nz)
        r = radius
        rows = math.ceil(r / aspect)
        for oy in range(-rows, rows):
            for ox in range(-r, r):
                nx, ny = (ox + 0.5) / r, -(oy + 0.5) * aspect / r
                if nx * nx + ny * ny > 1:
                    continue
                normal = (nx, ny, math.sqrt(1 - nx * nx - ny * ny))
                # Measured in the orbit's own frame, staying tidally locked is a plain shift in
                # longitude, so the map coordinates can be fixed here.
                lat = math.asin(max(-1.0, min(1.0, dot(normal, ORBIT_NORMAL))))
                lon = math.atan2(dot(normal, E1), dot(normal, E2))
                v = min(MOON_H - 1, int((0.5 - lat / math.pi) * MOON_H))
                u = int((lon / TAU + 0.5) * MOON_W) % MOON_W
                dither = BAYER[(oy & 3) * 4 + (ox & 3)]
                band = band_of(dot(normal, light), dither, PLANET_BANDS)
                self.pixels.append((ox, oy, v * 2 * MOON_W + u, band * 4, dither, *normal))

    def draw(self, buf, width, height, cx, cy, turn, position, earth_radius):
        """Draw the Moon at an orbit angle; returns True while it is deep in the Earth's shadow.

        `position` is the Moon's center relative to the Earth's, in pixels.
        """
        table = moon_table()
        albedo = moon_map()
        # The map's center, the familiar near side, faces back along the line to the Earth.
        shift = MOON_W - int((turn + math.pi) / TAU * MOON_W) % MOON_W
        px, py, pz = position
        lx, ly, lz = self.light
        r = self.radius
        along = px * lx + py * ly + pz * lz
        off_axis = math.sqrt(max(0.0, px * px + py * py + pz * pz - along * along))
        inner, edge = earth_radius * 0.8, earth_radius * 0.36
        eclipsed = along < 0 and off_axis < inner + edge + r
        for ox, oy, m, band4, dither, nx, ny, nz in self.pixels:
            x, y = cx + ox, cy + oy
            if not (0 <= x < width and 0 <= y < height):
                continue
            depth = 0
            if eclipsed and band4:
                qx, qy, qz = px + nx * r, py + ny * r, pz + nz * r
                a = qx * lx + qy * ly + qz * lz
                off = math.sqrt(max(0.0, qx * qx + qy * qy + qz * qz - a * a))
                k = (off - inner) / edge + (dither - 0.5) * 0.3
                depth = 3 if k <= 0 else max(0, 2 - int(k * 3))
            buf[y * width + x] = table[depth * BAND_COUNT * 4 + band4 + albedo[m + shift]]
        return eclipsed and off_axis < inner


# --------------------------------------------------------------------------------------- sky


class ValueNoise:
    """Smooth 2D value noise; `fbm` layers octaves of it."""

    def __init__(self, seed):
        rng = random.Random(seed)
        self.perm = list(range(256))
        rng.shuffle(self.perm)
        self.perm += self.perm
        self.values = [rng.random() for _ in range(256)]

    def at(self, x, y):
        xi, yi = math.floor(x), math.floor(y)
        fx, fy = x - xi, y - yi
        ux, uy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
        p, v = self.perm, self.values
        a, b = p[xi & 255], p[(xi + 1) & 255]
        y0, y1 = yi & 255, (yi + 1) & 255
        top = v[p[a + y0]] + (v[p[b + y0]] - v[p[a + y0]]) * ux
        bottom = v[p[a + y1]] + (v[p[b + y1]] - v[p[a + y1]]) * ux
        return top + (bottom - top) * uy

    def fbm(self, x, y, octaves):
        total, gain, reach = 0.0, 1.0, 0.0
        for _ in range(octaves):
            total += gain * self.at(x, y)
            reach += gain
            gain *= 0.5
            x, y = x * 2.03 + 9.1, y * 2.03 + 4.7
        return total / reach


SPACE_RGB = (2, 3, 9)
NEBULA_RGB = ((22, 30, 88), (58, 26, 104), (104, 30, 92), (18, 70, 96))
STAR_RGB = ((255, 255, 255), (255, 255, 255), (200, 220, 255), (255, 240, 200), (255, 200, 224), (180, 255, 240))
STARDUST_RGB = ((255, 241, 168), (255, 198, 242), (184, 241, 255), (255, 255, 255), (201, 184, 255))


def space_backdrop(width, height, seed, nebula):
    """A near-black sky, optionally crossed by a faint nebula band dithered to a few flat colors."""
    empty = pack(SPACE_RGB)
    if not nebula:
        return [empty] * (width * height)
    noise = ValueNoise(seed)
    grain = height * 0.34
    pixels = []
    for y in range(height):
        for x in range(width):
            # Distance from a line that slants up to the right through the middle of the canvas.
            off = ((y - height / 2) + 0.34 * (x - width / 2)) / (height * 0.33)
            if abs(off) > 1.8:
                pixels.append(empty)
                continue
            density = (noise.fbm(x / grain, y / grain, 4) - 0.42) * 2.8 * math.exp(-off * off)
            level = int(max(0.0, min(0.999, density)) * 3 + BAYER[(y & 3) * 4 + (x & 3)])
            if level == 0:
                pixels.append(empty)
                continue
            hue = max(0.0, min(0.999, (noise.fbm(x / grain / 1.8 + 31, y / grain / 1.8 + 17, 2) - 0.3) / 0.4)) * 3
            tint = mix(NEBULA_RGB[int(hue)], NEBULA_RGB[min(3, int(hue) + 1)], hue % 1)
            pixels.append(pack(mix(SPACE_RGB, tint, (0.0, 0.3, 0.55, 0.85)[level])))
    return pixels


class Starfield:
    """Twinkling stars over a fixed backdrop, plus a few that flare into four-point sparkles."""

    def __init__(self, width, height, rng, backdrop):
        self.width, self.height = width, height
        self.stars = []   # (buffer index, twinkle speed, phase, colors from dim to bright)
        self.flares = []  # (x, y, rgb, seconds between flares, phase)
        for _ in range(width * height // 64):
            x, y = rng.randrange(width), rng.randrange(height)
            rgb, magnitude = rng.choice(STAR_RGB), 0.25 + 0.75 * rng.random() ** 2.4
            speed, phase = rng.uniform(1.2, 5.5), rng.uniform(0, TAU)
            under = unpack(backdrop[y * width + x])
            levels = [
                pack(tuple(under[c] + rgb[c] * magnitude * (0.35 + 0.13 * k) for c in range(3))) for k in range(6)
            ]
            self.stars.append((y * width + x, speed, phase, levels))
        for _ in range(max(3, width * height // 1800)):
            x, y = rng.randrange(2, width - 2), rng.randrange(2, height - 2)
            self.flares.append((x, y, rng.choice(STAR_RGB[2:]), rng.uniform(3.0, 7.0), rng.random()))

    def draw(self, buf, t):
        sin = math.sin
        for i, speed, phase, levels in self.stars:
            buf[i] = levels[int((1 + sin(t * speed + phase)) * 2.999)]
        width = self.width
        for x, y, (r, g, b), period, phase in self.flares:
            pulse = max(0.0, sin(TAU * (t / period + phase))) ** 6
            core = 0.5 + 0.5 * pulse
            i = y * width + x
            add_light(buf, i, r * core, g * core, b * core)
            for reach, gain in ((1, 0.6), (2, 0.34)):
                glow = pulse * gain
                if pulse > reach * 0.4 - 0.3:
                    for j in (i - reach, i + reach, i - reach * width, i + reach * width):
                        add_light(buf, j, r * glow, g * glow, b * glow)


class Meteors:
    """Occasional shooting stars: a bright head dragging a fading tail."""

    def __init__(self, width, height, rng):
        self.width, self.height, self.rng = width, height, rng
        self.items = []  # [x, y, vx, vy, age, life]
        self.wait = rng.uniform(2.0, 5.0)

    def update(self, dt):
        rng = self.rng
        self.wait -= dt
        if self.wait <= 0:
            self.wait = rng.uniform(4.0, 9.0)
            speed, slope = rng.uniform(0.9, 1.5) * self.height, rng.uniform(0.25, 0.6)
            x, y = rng.uniform(0.1, 0.9) * self.width, rng.uniform(0.0, 0.5) * self.height
            vx, vy = rng.choice((-1, 1)) * speed * math.cos(slope), speed * math.sin(slope)
            self.items.append([x, y, vx, vy, 0.0, rng.uniform(0.45, 0.8)])
        for meteor in self.items:
            meteor[0] += meteor[2] * dt
            meteor[1] += meteor[3] * dt
            meteor[4] += dt
        self.items = [meteor for meteor in self.items if meteor[4] < meteor[5]]

    def draw(self, buf):
        width, height = self.width, self.height
        for x, y, vx, vy, age, life in self.items:
            speed = math.hypot(vx, vy)
            length = max(4, int(speed * 0.11))
            fade = math.sin(math.pi * age / life)
            for k in range(length):
                px, py = int(x - vx / speed * k), int(y - vy / speed * k)
                if 0 <= px < width and 0 <= py < height:
                    along = k / length
                    glow = fade * (1 - along) ** 2
                    add_light(buf, py * width + px, (255 - 115 * along) * glow, (255 - 65 * along) * glow, 255 * glow)


class Spark:
    __slots__ = ("x", "y", "vx", "vy", "age", "life", "rgb", "front", "big", "phase")


class Sparks:
    """Short-lived glitter. Each spark is one pixel that drifts, flickers and fades out."""

    def __init__(self):
        self.items = []

    def emit(self, x, y, vx, vy, life, rgb, front=True, big=False):
        spark = Spark()
        spark.x, spark.y, spark.vx, spark.vy = x, y, vx, vy
        spark.age, spark.life, spark.rgb = 0.0, life, rgb
        spark.front, spark.big = front, big
        spark.phase = (x * 12.9898 + y * 78.233) % TAU
        self.items.append(spark)

    def update(self, dt):
        alive = []
        for spark in self.items:
            spark.age += dt
            spark.x += spark.vx * dt
            spark.y += spark.vy * dt
            if spark.age < spark.life:
                alive.append(spark)
        self.items = alive

    def draw(self, buf, width, height, t, front):
        for spark in self.items:
            if spark.front != front:
                continue
            x, y = int(spark.x), int(spark.y)
            if not (0 <= x < width and 0 <= y < height):
                continue
            glow = (1 - spark.age / spark.life) ** 1.3
            if math.sin(t * 16 + spark.phase) < -0.3:
                glow *= 0.35
            r, g, b = scaled(spark.rgb, glow)
            i = y * width + x
            add_light(buf, i, r, g, b)
            if spark.big and glow > 0.5 and 0 < x < width - 1 and 0 < y < height - 1:
                for j in (i - 1, i + 1, i - width, i + width):
                    add_light(buf, j, r * 0.45, g * 0.45, b * 0.45)


# ------------------------------------------------------------------------------- orbit scene


class OrbitScene:
    """The Moon circling a turning Earth."""

    def __init__(self, seed, nebula=True, hurricane=False):
        self.seed = seed
        self.nebula = nebula
        self.hurricane = Hurricane(seed)
        self.show_hurricane = hurricane
        self.rng = random.Random(seed)
        self.time = 0.0
        self.size = None
        self.aspect = 1.0
        self.sparks = Sparks()
        self.stardust = 0.0
        self.event = ""

    def layout(self, width, height, aspect=1.0):
        """Fit the scene to a canvas whose pixels are `aspect` times taller than wide.

        Distances in the scene count pixel widths, so a height on screen is its rows times `aspect`.
        """
        self.size = (width, height)
        self.aspect = aspect
        radius = max(4, min(int(height * aspect * 0.30), int(width * 0.17)))
        moon_radius = max(2, round(radius * 0.27))
        self.center = (width // 2, height // 2)
        self.reach = min(radius * 2.9, width / 2 - moon_radius - 2)
        self.backdrop = space_backdrop(width, height, self.seed, self.nebula)
        self.stars = Starfield(width, height, random.Random(self.seed), self.backdrop)
        self.meteors = Meteors(width, height, random.Random(self.seed + 1))
        self.earth = Globe(radius, EARTH_AXIS, SUN, aspect)
        self.earth.place(width, height, *self.center)
        self.moon = Moon(moon_radius, SUN, aspect)
        self.sparks.items.clear()

    def _moon(self):
        """The Moon's orbit angle and its position relative to the Earth, in pixels."""
        turn = MOON_START + TAU * self.time / MOON_SECONDS
        return turn, scaled(in_orbit_plane(turn), self.reach)

    def _shadow(self, position):
        """The Moon as a shadow caster, or None while its shadow misses the Earth."""
        along = dot(position, SUN)
        reach = self.earth.radius + self.moon.radius * 1.3
        if along > 0 and dot(position, position) - along * along < reach * reach:
            return (*position, self.moon.radius)
        return None

    def update(self, dt):
        self.time += dt
        rng = self.rng
        _, (x, y, z) = self._moon()
        cx, cy = self.center
        self.stardust += dt * 26
        while self.stardust >= 1:
            self.stardust -= 1
            angle, spread = rng.uniform(0, TAU), self.moon.radius * math.sqrt(rng.random())
            self.sparks.emit(
                cx + x + math.cos(angle) * spread, cy - y / self.aspect + math.sin(angle) * spread / self.aspect,
                rng.uniform(-2, 2), rng.uniform(-2, 2), rng.uniform(0.9, 2.2), rng.choice(STARDUST_RGB),
                front=z >= 0, big=rng.random() < 0.16,
            )
        self.sparks.update(dt)
        self.meteors.update(dt)

    def render(self):
        width, height = self.size
        t = self.time
        buf = self.backdrop[:]
        self.stars.draw(buf, t)
        self.meteors.draw(buf)
        turn, position = self._moon()
        cx, cy = self.center
        moon_at = (cx + round(position[0]), cy - round(position[1] / self.aspect))
        shadow = self._shadow(position)
        storm = self.hurricane if self.show_hurricane else None
        self.earth.render(TAU * t / DAY_SECONDS, int(t * 5), shadow, storm, t)
        behind = position[2] < 0
        self.sparks.draw(buf, width, height, t, front=False)
        if behind:
            in_earth_shadow = self.moon.draw(buf, width, height, *moon_at, turn, position, self.earth.radius)
        self.earth.draw(buf)
        self.sparks.draw(buf, width, height, t, front=True)
        if not behind:
            in_earth_shadow = self.moon.draw(buf, width, height, *moon_at, turn, position, self.earth.radius)
        self.event = "lunar eclipse" if in_earth_shadow else "solar eclipse" if shadow else ""
        return buf


# ---------------------------------------------------------------------------------- terminal

XTERM_CUBE = (0, 95, 135, 175, 215, 255)


def nearest_256(r, g, b):
    """The xterm 256-color index closest to an RGB color."""
    cube = [min(range(6), key=lambda k, v=v: abs(XTERM_CUBE[k] - v)) for v in (r, g, b)]
    cube_error = sum((XTERM_CUBE[k] - v) ** 2 for k, v in zip(cube, (r, g, b)))
    step = min(23, max(0, round(((r + g + b) / 3 - 8) / 10)))
    gray_error = sum((8 + 10 * step - v) ** 2 for v in (r, g, b))
    return 232 + step if gray_error < cube_error else 16 + 36 * cube[0] + 6 * cube[1] + cube[2]


def send(fd, text):
    data = text.encode()
    while data:
        data = data[os.write(fd, data):]


class Screen:
    """Draws pixel buffers on the terminal, two pixels per cell, sending only cells that changed.

    The last terminal line is kept for a line of status text.
    """

    def __init__(self, write, truecolor):
        self.write = write
        self.truecolor = truecolor
        self._codes = {}
        self.resize(0, 1)

    def resize(self, columns, lines):
        self.columns, self.lines = columns, lines
        self.width, self.height = columns, 2 * (lines - 1)
        self.shown = None  # the pixel buffer now on screen; None forces a full repaint
        self.status = None

    def _code(self, color):
        code = self._codes.get(color)
        if code is None:
            if len(self._codes) > 8192:
                self._codes.clear()
            r, g, b = unpack(color)
            code = f"2;{r};{g};{b}" if self.truecolor else f"5;{nearest_256(r, g, b)}"
            self._codes[color] = code
        return code

    def present(self, pixels, status):
        """Show a pixel buffer and a (text, rgb) status line."""
        width = self.width
        out = []
        shown = self.shown
        if shown is None:
            out.append("\x1b[0m\x1b[2J")
            shown = [-1] * len(pixels)
            self.status = None
        code = self._code
        fg = bg = None
        for line in range(self.lines - 1):
            start = line * 2 * width
            top, bottom = pixels[start:start + width], pixels[start + width:start + 2 * width]
            old_top, old_bottom = shown[start:start + width], shown[start + width:start + 2 * width]
            if top == old_top and bottom == old_bottom:
                continue
            cursor = -1
            for x in range(width):
                upper, lower = top[x], bottom[x]
                if upper == old_top[x] and lower == old_bottom[x]:
                    continue
                if x != cursor:
                    out.append(f"\x1b[{line + 1};{x + 1}H")
                cursor = x + 1
                if upper == lower:
                    if lower != bg:
                        bg = lower
                        out.append(f"\x1b[48;{code(lower)}m")
                    out.append(" ")
                    continue
                if upper != fg and lower != bg:
                    fg, bg = upper, lower
                    out.append(f"\x1b[38;{code(upper)};48;{code(lower)}m")
                elif upper != fg:
                    fg = upper
                    out.append(f"\x1b[38;{code(upper)}m")
                elif lower != bg:
                    bg = lower
                    out.append(f"\x1b[48;{code(lower)}m")
                out.append("▀")
        if status != self.status:
            self.status = status
            text, rgb = status
            out.append(f"\x1b[{self.lines};1H\x1b[0m\x1b[2K\x1b[38;{code(pack(rgb))}m{text[:self.columns]}")
        if out:
            # Synchronized-update markers let the terminal paint the frame in one go.
            self.write("\x1b[?2026h" + "".join(out) + "\x1b[0m\x1b[?2026l")
        self.shown = pixels


class Terminal:
    """Switches the terminal to a full-screen, key-at-a-time mode and puts it back afterwards."""

    ENTER = "\x1b[?1049h\x1b[?25l\x1b[?7l\x1b[0m\x1b[2J"   # alternate screen, no cursor, no line wrap
    LEAVE = "\x1b[?2026l\x1b[0m\x1b[?7h\x1b[?25h\x1b[?1049l"

    def __init__(self, in_fd, out_fd):
        self.in_fd, self.out_fd = in_fd, out_fd
        self.saved = None

    def enter(self):
        self.saved = termios.tcgetattr(self.in_fd)
        tty.setcbreak(self.in_fd)
        send(self.out_fd, self.ENTER)

    def leave(self):
        try:
            send(self.out_fd, self.LEAVE)
        except OSError:
            pass  # the terminal is already gone, so there is nothing left to restore
        if self.saved is not None:
            termios.tcsetattr(self.in_fd, termios.TCSADRAIN, self.saved)

    def size(self):
        size = os.get_terminal_size(self.out_fd)
        return size.columns, size.lines

    def pixel_aspect(self):
        """How many times taller than wide one drawn pixel is, or None if the terminal does not say.

        A pixel is as wide as a text cell and half as tall. A terminal that knows its size in screen
        pixels reports it along with its size in cells, and from the two comes the size of a cell.
        """
        try:
            report = fcntl.ioctl(self.out_fd, termios.TIOCGWINSZ, bytes(8))
        except OSError:
            return None
        lines, columns, across, down = struct.unpack("HHHH", report)
        if not (lines and columns and across and down):
            return None
        return (down / lines / 2) / (across / columns)

    def keys(self, timeout):
        """Characters typed within `timeout` seconds, or "" if none. Raises EOFError at end of input."""
        ready, _, _ = select.select([self.in_fd], [], [], max(0.0, timeout))
        if not ready:
            return ""
        data = os.read(self.in_fd, 64)
        if not data:
            raise EOFError
        return data.decode("utf-8", "ignore")


# --------------------------------------------------------------------------------------- app

HINT_RGB = (120, 124, 150)
NOTE_RGB = (255, 214, 130)
SPEEDS = (0.25, 0.5, 1.0, 2.0, 4.0)
MIN_COLUMNS, MIN_LINES = 24, 9
# A pixel shape outside this range is taken as a wrong report rather than a real font.
MIN_ASPECT, MAX_ASPECT = 0.5, 2.0


class App:
    def __init__(self, terminal, screen, scene, fps, aspect=None):
        self.terminal, self.screen, self.scene = terminal, screen, scene
        self.aspect = aspect  # how tall a pixel is for its width; None asks the terminal at every resize
        self.pixel = 1.0
        self.interval = 1 / fps
        self.running = True
        self.paused = False
        self.resized = True
        self.speed = SPEEDS.index(1.0)
        self.note = ""
        self.note_until = 0.0
        self.hints_until = 0.0

    def run(self):
        signal.signal(signal.SIGWINCH, self._on_resize)
        signal.signal(signal.SIGTERM, self._on_terminate)
        signal.signal(signal.SIGHUP, self._on_terminate)
        signal.signal(signal.SIGTSTP, self._on_suspend)
        signal.signal(signal.SIGCONT, self._on_resume)
        self.terminal.enter()
        try:
            self._loop()
        except (KeyboardInterrupt, EOFError):
            pass
        finally:
            self.terminal.leave()

    def _on_resize(self, signum, frame):
        self.resized = True

    def _on_terminate(self, signum, frame):
        raise SystemExit(128 + signum)

    def _on_suspend(self, signum, frame):
        # Hand the shell a normal terminal before stopping for Ctrl-Z.
        self.terminal.leave()
        signal.signal(signal.SIGTSTP, signal.SIG_DFL)
        os.kill(os.getpid(), signal.SIGTSTP)

    def _on_resume(self, signum, frame):
        signal.signal(signal.SIGTSTP, self._on_suspend)
        self.terminal.enter()
        self.resized = True

    def _loop(self):
        clock = time.monotonic
        due = last = clock()
        self.hints_until = due + 7
        while self.running:
            now = clock()
            if now < due:
                self._handle(self.terminal.keys(due - now), now)
                continue
            self._handle(self.terminal.keys(0), now)
            self._frame(now, min(now - last, 0.1))
            last = now
            due = max(due + self.interval, now)

    def _frame(self, now, dt):
        screen = self.screen
        if self.resized:
            self.resized = False
            screen.resize(*self.terminal.size())
            self.pixel = min(MAX_ASPECT, max(MIN_ASPECT, self.aspect or self.terminal.pixel_aspect() or 1.0))
        if screen.columns < MIN_COLUMNS or screen.lines < MIN_LINES:
            screen.present([0] * (screen.width * screen.height), ("window too small", NOTE_RGB))
            return
        scene = self.scene
        if (scene.size, scene.aspect) != ((screen.width, screen.height), self.pixel):
            scene.layout(screen.width, screen.height, self.pixel)
        if not self.paused:
            scene.update(dt * SPEEDS[self.speed])
        screen.present(scene.render(), self._status(now))

    def _status(self, now):
        if now < self.hints_until:
            return (" gravitty   p pause  +/- speed  h hurricane  q quit", HINT_RGB)
        if self.paused:
            return (" paused", NOTE_RGB)
        if now < self.note_until:
            return (f" {self.note}", NOTE_RGB)
        event = self.scene.event
        return (f" {event}" if event else "", NOTE_RGB)

    def _say(self, note, now):
        self.note, self.note_until, self.hints_until = note, now + 2.0, 0.0

    def _handle(self, chars, now):
        if chars.startswith("\x1b") and len(chars) > 1:
            return  # arrow keys and the like arrive as escape sequences
        for char in chars:
            if char in "qQ\x1b":
                self.running = False
            elif char in "pP":
                self.paused = not self.paused
                self.hints_until = 0.0  # make room for the "paused" note
            elif char == "\x0c":
                self.resized = True  # Ctrl-L repaints everything, as it does in most full-screen programs
            elif char in "+=-_":
                self.speed = min(len(SPEEDS) - 1, max(0, self.speed + (1 if char in "+=" else -1)))
                self._say(f"speed {SPEEDS[self.speed]:g}x", now)
            elif char in "hH":
                self.scene.show_hurricane = not self.scene.show_hurricane
                self._say(f"hurricane {'on' if self.scene.show_hurricane else 'off'}", now)
            else:
                self.hints_until = now + 6  # any other key brings the key hints back


def main():
    parser = argparse.ArgumentParser(description="A pixel-art Earth and Moon for a color terminal.")
    parser.add_argument("--fps", type=int, default=30, help="frames per second, 5 to 60 (default 30)")
    parser.add_argument(
        "--colors", choices=("auto", "true", "256"), default="auto",
        help="24-bit color, or the 256-color palette for terminals without it (default: read COLORTERM)",
    )
    parser.add_argument("--seed", type=int, default=7, help="seed for the stars, the nebula and the shooting stars")
    parser.add_argument(
        "--hurricane", action="store_true", help="start with the hurricane off the US northeast coast shown (key h)"
    )
    parser.add_argument(
        "--aspect", type=float,
        help="how many times taller than wide one pixel is; by default the terminal is asked, and 1 is used "
        "when it does not say",
    )
    args = parser.parse_args()
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        sys.exit("gravitty draws on a terminal; run it directly, not through a pipe.")
    truecolor = args.colors == "true" or (
        args.colors == "auto" and os.environ.get("COLORTERM", "").lower() in ("truecolor", "24bit")
    )
    out_fd = sys.stdout.fileno()
    app = App(
        Terminal(sys.stdin.fileno(), out_fd),
        Screen(functools.partial(send, out_fd), truecolor),
        # The nebula is all dark tints, which the 256-color palette can only show as gray blotches.
        OrbitScene(args.seed, nebula=truecolor, hurricane=args.hurricane),
        min(60, max(5, args.fps)),
        args.aspect,
    )
    app.run()


if __name__ == "__main__":
    main()
