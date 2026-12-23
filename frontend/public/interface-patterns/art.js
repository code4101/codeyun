const icons={
 grid:'<rect x="3" y="3" width="7" height="7" rx="1.3"/><rect x="14" y="3" width="7" height="7" rx="1.3"/><rect x="3" y="14" width="7" height="7" rx="1.3"/><rect x="14" y="14" width="7" height="7" rx="1.3"/>',
 list:'<path d="M8 5h13M8 12h13M8 19h13M3 5h.4M3 12h.4M3 19h.4"/>',
 book:'<path d="M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14"/>',
 clock:'<path d="M3 11a9 9 0 1 1 2 7M3 5v6h6m3-4v6l3 2"/>',
 mark:'<path d="M5 21V5q0-2 2-2h10q2 0 2 2v16l-7-4.6Z"/>',
 search:'<circle cx="10.6" cy="10.6" r="7.5"/><path d="m16 16 5 5"/>',
 moon:'<path d="M21 14a9.1 9.1 0 1 1-11-11A8.1 8.1 0 0 0 21 14Z"/>',
 sun:'<circle cx="12" cy="12" r="4"/><path d="M12 1v2m0 18v2M1 12h2m18 0h2M4 4l1.5 1.5m13 13L20 20M4 20l1.5-1.5m13-13L20 4"/>',
 shuffle:'<path d="M2 6h3c6 0 7 12 13 12h4m-4-4 4 4-4 4M2 18h3q2.5 0 4-3m5-6q2-3 4-3h4m-4-4 4 4-4 4"/>',
 compare:'<rect x="3" y="4" width="7" height="16" rx="1.5"/><rect x="14" y="4" width="7" height="16" rx="1.5"/>',
 filter:'<path d="M3 7h3m5 0h10M3 17h10m5 0h3"/><circle cx="8.5" cy="7" r="2.5"/><circle cx="15.5" cy="17" r="2.5"/>',
 right:'<path d="m9 5 7 7-7 7"/>',down:'<path d="m5 9 7 7 7-7"/>',arrow:'<path d="M3 12h18m-7-7 7 7-7 7"/>',
 back:'<path d="M21 12H3m7 7-7-7 7-7"/>',up:'<path d="M12 21V3m-7 7 7-7 7 7"/>',
 x:'<path d="m5 5 14 14M5 19 19 5"/>',menu:'<path d="M3 5h18M3 12h18M3 19h18"/>',
 check:'<path d="m4 12 5 5 11-11"/>', plus:'<path d="M3 12h18M12 3v18"/>',minus:'<path d="M3 12h18"/>',
 link:'<path d="m10 14 4-4m-3-4 2-2a5 5 0 1 1 7 7l-3 3m-4 4-2 2a5 5 0 1 1-7-7l3-3"/>',
 image:'<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="m4 18 5-5 3 3 4-5 5 6"/>'
}
function icon(key,size=19){return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.8" aria-hidden="true">${icons[key]}</svg>`}
const logo=`<svg width="42" height="45" viewBox="0 0 46 46" fill="#ffd446" stroke="#1e1d18" stroke-linejoin="round" stroke-linecap="round" stroke-width="2.2" aria-hidden="true">
<path d="M5 11 32 3a4 4 0 0 1 5 3l5 26q1 3-3 4L12 44a5 5 0 0 1-6-4L2 16q-1-4 3-5Z" fill="#1e1d18"/>
<path d="m9 34 31-9q-3 4 0 9l-29 8q-7 1-5-5Z" fill="white"/>
<path d="m6 37-4-22q0-3 4-4l27-8q3-1 4 3l4 20-30 8q-4 1-5 3Z"/>
<path d="m8 11 4 22m3-17 15-4m-14 9 10-3M14 38l21-6"/></svg>`
const ink='#20201d'
const path=(d,fill='none',w=2.15)=>`<path d="${d}" fill="${fill}" stroke-width="${w}"/>`
const ring=(x,y,r,c='white',w=2.15)=>`<circle cx="${x}" cy="${y}" r="${r}" fill="${c}" stroke-width="${w}"/>`
const box=(x,y,w,h,c='white',r=2)=>`<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${r}" fill="${c}"/>`
function drawing(n){
 const y='#ffd046', Y=d=>path(d,y), B=d=>path(d,ink), W=d=>path(d,'white'), P=d=>path(d), dot=(x,z)=>ring(x,z,1.6,ink,0)
 const art=[
 ring(23,25,18,ink)+ring(22,23,18,y)+ring(22,23,14)+B('m18 20 13-6-6 13Z')+Y('m18 20 7 7-13 6Z')+P('M22 11v1m0 22v1M10 23h1m22 0h1m4-17h6m-3-3v6'),
 B('M29 4 9 28h13l-3 17 22-26H27Z')+Y('M27 3 7 27h13l-3 17 21-26H25Z')+P('m7 10 5 5m-9 2 4 2m30 12 5 4m-10 1 2 5'),
 W('M13 23q7-4 9-14c1-9 10-3 6 5l-1 5h13q6 0 2 7 3 3-1 6 2 4-2 6 1 5-6 5H23l-10-3Z')+box(4,21,10,22,y)+dot(9,37)+P('M38 26h4m-5 6h4m-6 6h4M9 9l4 4m2-10 2 5m19 3 4-4'),
 box(21,4,6,40)+Y('M5 8h28l7 6-7 6H5Z')+W('M43 24H15l-7 6 7 6h28Z')+P('M14 14h14m-6 16h13M15 44h18'),
 ring(23,25,18,ink)+ring(22,23,18,y)+P('M22 10v13l8 5m-8 8v-1M9 23h1m12-13v1M35 23h-1M38 9l4-4m0 9 4-2')+dot(22,23),
 W('m4 33 20-10 20 10-20 10Z')+W('m4 24 20-10 20 10-20 10Z')+Y('m4 15 20-10 20 10-20 10Z')+P('M16 15l8-4'),
 Y('M6 26C4 9 21 1 35 10l4-5 2 15-15-2 5-4Q16 7 12 26Z')+W('M42 23C44 40 27 48 13 39l-4 5-2-15 15 2-5 4q15 7 19-12Z'),
 W('M11 7q0 12 10 17-10 5-10 17h26q0-12-10-17Q37 19 37 7Z')+Y('M15 15h18l-9 8ZM13 40l11-9 11 9Z')+box(8,3,32,5,y)+box(8,40,32,5,y)+dot(24,27),
 W('m4 13 13-6 14 6 13-6v29l-13 6-14-6-13 6Z')+P('M17 7v29m14-23v29')+Y('M24 32Q4 8 24 6q20 2 0 26Z')+ring(24,16,4),
 Y('M6 35q6-5 6-15c0-19 24-19 24 0q0 10 6 15Z')+W('M19 35a5 6 0 0 0 10 0Z')+P('M24 6V3M6 18q0-5 4-10m32 10q0-5-4-10m-20 13q0-5 3-7'),
 box(5,8,29,30,y)+box(12,15,30,28)+P('M18 23h17m-17 6h17m-17 6h10'),
 box(2,11,44,27,y,4)+P('M8 18h1m5 0h1m5 0h1m5 0h1m5 0h1m5 0h1M9 24h1m5 0h1m5 0h1m5 0h1m5 0h1')+box(13,29,22,4),
 W('M14 28q1 10 15 10l9 6v-8Q53 22 32 17Z')+Y('M9 40V30Q-8 9 20 6q26 2 13 22-5 5-16 5Z')+dot(12,20)+dot(20,20)+dot(28,20),
 Y('M24 42C-15 16 12-5 24 13 36-5 63 16 24 42Z')+P('m37 4 2-2m2 6 4-2M9 17q1-4 5-4')
 ]
 const frame=d=>box(3,6,42,36,'white',4)+P('M3 15h42')+dot(9,11)+dot(14,11)+d
 const tiles=[5,25].map(x=>box(x+2,19,15,8,y)+box(x+2,31,15,7)).join('')
 const rows=P('M10 21h27M10 27h21M10 33h26')
 const pics={
  15:frame(box(8,19,30,9,y)+P('m34 27 5 5M9 34h18')),
  16:frame(box(8,19,8,8,y)+box(8,31,8,7)+P('M21 20h17m-17 5h12m-12 7h17m-17 5h13')),
  17:frame(Y('M7 37l10-14 9 10 6-6 9 10Z')+ring(31,22,3,y)),
  18:frame(tiles), 19:frame(box(7,18,7,20,y)+P('m22 26 8-6 8 11H22Z')),
  20:frame(P('M11 28h26')+ring(12,28,4,y)+ring(24,28,4)+ring(36,28,4)),
  21:frame(P('M10 23h28M10 33h28')+ring(18,23,4,y)+ring(30,33,4,y)),
  51:frame(box(7,19,11,19,y)+P('M23 22h16M23 28h12m-12 6h16')),
  52:frame(rows+Y('M22 26h10v-6l10 9-10 9v-6H22Z')),
  53:frame(box(8,24,32,10,y)+P('M9 20h22M9 38h22')),
  54:frame(tiles),55:frame(box(15,20,18,16,y)+P('m11 24-4 4 4 4m26-8 4 4-4 4')),
  56:frame(box(6,18,36,6,y)+box(6,30,36,6,y)+rows),
  57:frame(box(8,25,8,8)+box(20,25,8,8,y)+box(32,25,8,8)),
  58:frame(rows+Y('M28 36V26h-6l9-9 9 9h-6v10Z')),
  59:frame(rows+box(34,18,7,21,y)),60:frame(box(16,18,13,21,y)+P('M7 22h5m-5 6h5m21 3h7m-7 5h6')),
  61:frame(rows+P('M16 17v22')+box(18,24,22,7,y)),62:frame(rows+ring(35,33,9,y)+P('M31 33h8m-4-4v8'))
 }
 // Small schematic previews, keyed by position in the book.
 const arrow=B('m23 22 15 8-8 1-3 7Z'), lines=P('M10 22h25m-25 6h20m-20 6h25')
 const band=box(7,19,34,7,y), pop=box(13,21,23,14,y), label=box(10,23,28,10)
 const check=P('m18 28 4 4 9-10'), bars=box(10,27,6,10,y)+box(21,19,6,18)+box(32,23,6,14,y)
 const phone=d=>box(10,2,28,44,'white',5)+P('M20 6h8m-4 36h.2')+d
 const bubble=W('M12 8h24q8 0 8 8v10q0 8-8 8h-9L15 43v-9h-3q-8 0-8-8V16q0-8 8-8Z')
 const drawings={
 22:tiles,23:box(8,22,23,15,y)+box(16,18,24,15),
 24:ring(24,28,10,y)+P('M21 25a3 3 0 1 1 4 3v2')+dot(25,34),
 25:band+arrow,26:lines,27:P('M12 32 24 22 36 32')+ring(24,22,5,y)+ring(12,32,4)+ring(36,32,4),
 28:lines+pop,29:P('M18 32l-2 2a5 5 0 0 1-7-7l6-6q5-4 9 0m3 3 2-2a5 5 0 0 1 7 7l-6 6q-5 4-9 0M17 30l11-6'),
 30:box(8,19,14,18,y)+P('M15 28h23m-6-6 6 6-6 6'),31:band+box(9,24,25,13)+P('M14 28h15m-15 5h11'),
 32:lines+box(6,31,36,8,y),33:label+dot(16,28)+dot(22,28)+dot(28,28),34:pstep(),
 35:box(8,22,8,10,y)+P('m20 23 5 5-5 5m10-10 5 5-5 5'),36:lines+box(36,20,5,11,y),
 37:box(8,23,9,9)+box(31,23,9,9,y)+P('M18 28h10m-4-4 4 4-4 4'),
 38:band+box(7,26,10,12,y),39:box(12,19,24,19,y),40:tiles,41:band+P('M9 31h29M9 36h21'),
 42:box(8,19,10,6,y)+box(19,19,10,6)+box(8,25,32,13),43:band+box(7,33,34,5),
 44:band+P('M10 32h23m-1-11 3 3 3-3'),45:pop+arrow,46:P('M8 21h11m-7 7h7m-11 7h11')+box(23,19,17,19,y),
 47:box(7,18,12,9)+box(28,29,12,9,y),48:pop+P('M8 28h33m-4-4 4 4-4 4m-25 0-4-4 4-4'),
 49:box(8,19,12,18,y)+P('M25 20h12M25 26h10M25 32h12'),50:tiles,
 63:box(7,23,11,11)+box(18,23,11,11,y)+box(29,23,11,11),64:pop+arrow,65:lines+box(27,17,15,23,y),
 66:box(13,22,22,13,y)+check,67:band+P('M11 31h14m-14 5h21')+arrow,68:W('M7 28Q24 9 41 28 24 47 7 28Z')+ring(24,28,6,y),
 69:label+box(10,23,17,10,y),70:ring(24,28,10,y)+P('m20 24 8 8m-8 0 8-8'),
 71:P('M9 26h19q10 0 10 10M16 20l-7 6 7 6'),72:lines+ring(33,31,9,y)+P('M33 26v5l4 2'),
 73:box(8,22,12,12,y)+B('m28 21 10 7-10 7Z'),
 74:box(8,20,11,17,y)+box(23,19,17,19)+P('M25 33l6-8 6 7'),75:bars+box(16,17,23,9,y),
 76:bars+arrow,77:bars+P('M6 26h36'),78:bars+box(18,18,12,21,'#ffd04666'),
 79:bars+ring(21,25,8,'#ffffff99')+P('m27 31 8 7'),80:band+P('M18 20v17m11-17v17M8 32h32'),
 81:ring(24,28,10,y)+P('M24 18v10l8 5M24 28l-8 5'),82:P('m8 35 8-13 10 9 12-11M9 23l9 11 8-14 12 16'),83:tiles,84:box(7,19,19,19,y)+box(26,19,14,9)+box(26,28,14,10),
 85:label+ring(35,30,8,y)+P('m31 29 3 3 5-6'),86:box(8,22,8,12)+box(20,22,8,12,y)+box(32,22,8,12),
 87:P('M7 28h7m20 0h7')+box(17,22,14,12,y),88:label+P('M14 28h16'),89:label+box(19,16,20,10,y),
 90:label+dot(16,28)+dot(22,28)+dot(28,28)+P('M11 37h14'),91:label+box(16,24,17,8,y)+P('M14 28h15'),
 92:band+P('m31 21 3 3 3-3M10 31h22m-22 5h14'),93:lines+ring(33,28,9,y)+P('M28 28h10m-5-5v10'),
 94:box(9,21,12,13,y)+P('m11 26 5 5 9-11M27 29h11'),95:label+ring(35,30,8,y)+P('M35 26v4')+dot(35,34),
 96:tiles,97:ring(17,24,6,y)+W('M8 37q9-15 18 0Z')+P('M27 23h12m-12 5h8'),
 98:pop+P('M8 27V17h16m-5-4 5 4-5 4'),99:band+arrow,100:P('M8 20h32m-26 8h20m-14 8h8'),
 101:lines+ring(32,28,9,y)+P('M32 23v6h5'),102:band+lines,103:pstep(),104:pop+check,105:band+box(9,27,11,10)+P('M25 30h12m-12 6h9'),
 106:lines+box(8,19,6,18,y),107:pop+dot(18,28)+dot(24,28)+dot(30,28),
 119:box(6,18,36,21,ink)+box(10,23,20,6,y),120:ring(17,28,9,y)+ring(30,28,9,'#22222288'),
 121:box(9,20,30,17,y,7),122:box(10,20,28,17)+P('m16 34 6-12 6 12m-9-4h7'),
 123:path('M9 21h30M9 28h30M9 35h30','none',1),124:P('M10 22h28')+B('M10 29h24v5H10Z'),125:tiles+arrow
 }
 function pstep(){return P('M10 28h28')+ring(11,28,4)+ring(24,28,4,y)+ring(37,28,4)}
 if(drawings[n])pics[n]=frame(drawings[n])
 if(n===99)pics[n]=bubble+Y('M24 12v17M15 21h18')
 if(n===107)pics[n]=bubble+dot(15,21)+dot(24,21)+dot(33,21)
 if(n===103)pics[n]=P('M34 10 12 24l22 14')+ring(34,10,6,y)+ring(12,24,6,y)+ring(34,38,6)
 if(n>=108&&n<=118){
  const mobile=[box(15,11,18,7,y)+box(15,20,18,7)+box(15,29,18,7),box(16,14,16,20,y)+P('M11 24h4m18 0h4'),
  ring(24,20,8,y)+arrow,box(13,31,22,7,y),box(14,12,8,8,y)+box(14,25,8,8)+P('M25 15h9m-9 13h9'),
  P('M16 13h16M16 19h16M16 25h16m-12 6 4 5 4-5'),box(18,14,12,20,y),box(13,18,22,11)+ring(30,23,4,y),
  ring(24,24,9,y)+P('M24 18v6l4 2'),box(14,15,11,19,y)+P('M21 25h21m-7-7 7 7-7 7'),ring(24,23,8,y)]
  pics[n]=phone(mobile[n-108])
 }
 return `<svg class="drawing" viewBox="0 0 48 48" stroke="${ink}" stroke-width="2.15" stroke-linecap="round" stroke-linejoin="round" fill="none" aria-hidden="true">${art[n-1]||pics[n]}</svg>`
}

// Chapter plates use the same pen, paper and accent colours as the card drawings.
function plate(n){
 if(n===1)return '<img alt="" src="banner.svg">'
 const y='#ffcf36',K='#1f1e1b',Y=d=>path(d,y,3),W=d=>path(d,'white',3),P=d=>path(d,'none',3),B=d=>path(d,K,3)
 const tiles=(x,z)=>box(x,z,73,36,y,4)+box(x,z+45,73,32,'white',4)
 const rows=[0,1,2].map(i=>box(210,76+31*i,20,19,i===1?y:'white',4)+P('M241 '+(81+i*31)+'h101m-101 9h64')).join('')
 const pic=[
  '', '',
  P('M280 90v29h-60v15m60-15v15m0-15h60v15')+box(248,68,64,32,y,5)+[202,262,322].map(x=>box(x,131,36,24,'white',5)).join(''),
  W('m207 76 47 10 50-12 47 11v71l-47-11-50 10-47-10Z')+Y('m254 86 50-12v71l-50 10Z')+P('M218 109q50-38 48 13t57-14')+B('M324 121q-30-36 0-38 30 2 0 38Z')+ring(324,98,5,'white',0),
  tiles(202,73)+box(284,73,70,77,'url(#h4)',4)+box(290,80,58,61,'white',4)+P('M301 94h34m-34 11h21')+box(302,118,33,12,y,3),
  rows+P('M215 115l6 6 14-18'),
  box(206,76,43,35)+box(259,76,43,35,y)+box(312,76,43,35)+P('M218 94h19m-10-9v18m43-9 8 8 16-20m30 12h19M211 129h120m-120 14h95'),
  P('M205 154h148M207 71v83')+box(221,114,21,39,y)+box(253,86,21,67)+box(285,101,21,52,'url(#h7)')+box(317,69,21,84,y),
  box(208,73,144,25)+P('M221 80v11m10-5h52M208 110h144m-144 15h102')+box(280,136,72,21,y,5)+P('M300 146h32'),
  ring(225,92,20,y)+ring(225,88,6)+W('M212 107q13-21 26 0-13 10-26 0Z')+P('M259 80h96m-96 13h72')+Y('M258 111h92q9 0 9 9v17q0 9-9 9h-44l-16 13v-13h-32q-8 0-8-9v-18q0-8 8-8Z')+[282,303,324].map(x=>ring(x,129,3,K)).join(''),
  box(205,73,146,29,y,6)+P('M222 87h90M210 117h100m-100 13h66m-66 13h84')+box(317,113,35,37,'url(#h10)'),
  B('m207 148 33-76h11l32 76h-18l-7-17h-30l-7 17Z')+W('m244 91 10 28h-20Z')+ring(312,93,21,y)+ring(338,124,21,'url(#h11)')+ring(300,134,20,K)
 ][n]
 const tab=box(192,37,186,138,K,12)+box(185,30,186,138,'white',12)+Y('M185 58V42q0-12 12-12h162q12 0 12 12v16Z')+ [200,211,222].map(x=>ring(x,44,1.6,K)).join('')
 const badge=['','','m12 2 10 10-10 10L2 12Z','M2 12h20m-9-9 9 9-9 9','M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z','M4 6h16M4 12h16M4 18h16','m6 13 8-11-1 8h6l-9 12 1-9Z','M3 20V9m6 11V4m6 16v-7m6 7V6','M2 12l7 7L22 5','M12 21Q-4 10 4 5q4-3 8 2 4-5 8-2 8 5-8 16Z','M6 2h12v20H6ZM11 18h2','M2 22l2-7L17 2l5 5L9 20ZM5 14l5 5'][n]
 return `<svg class="plate" viewBox="0 0 530 200" stroke="${K}" stroke-linejoin="round" stroke-linecap="round" stroke-width="3" fill="none" aria-hidden="true">
 <defs><pattern id="h${n}" width="6" height="6" patternUnits="userSpaceOnUse"><circle cx="2" cy="2" r="1.2" fill="${K}" stroke="none"/></pattern></defs>
 <circle cx="389" cy="123" r="63" fill="url(#h${n})" stroke="none"/>
 <path d="M2 139C98 188 132 58 76 97S129 179 206 121" stroke-dasharray="5 8" stroke-width="2"/>
 <g transform="rotate(${n%2?-6:5} 275 95)">${tab+pic}</g>
 <g transform="rotate(12 390 119)">${ring(394,126,43,K)+ring(390,121,43,y)+ring(390,121,36,'none',1.8)}<path d="${badge}" transform="translate(366 97) scale(2)" stroke-width="2"/></g>
 ${B('m144 119 55 25-25 5-14 21Z')+P('m128 117-16-7m23-5-8-17m21 16 5-12M436 72l12-14m-5 25 19-5m-40-14 4-19')}
 <path fill="${K}" d="M100 42q2 13 13 15-11 2-13 15-2-13-13-15 11-2 13-15ZM471 119q1 10 11 12-10 2-11 12-1-10-11-12 10-2 11-12Z"/>
 </svg>`
}

