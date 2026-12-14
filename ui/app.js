"use strict";
const $=id=>document.getElementById(id), one=s=>document.querySelector(s);
const paths={
home:'M3 10 12 2l9 8v11H15v-7H9v7H3Z',
calendar:'M4 5h16v16H4z M8 3v4m8-4v4M4 10h16M8 14h2m4 0h2m-8 3h2',
attendance:'M3 21v-3a6 6 0 0 1 6-6h1q3 0 4 2M13 6a4 4 0 1 1-8 0 4 4 0 1 1 8 0M14 18l3 3 5-7',
changes:'M5 12a7 7 0 0 1 14 0l2 5H3l2-5M10 20q2 3 4 0M12 3v2',
history:'M3 12a9 9 0 1 0 3-7L3 8M3 3v5h5M12 7v5l4 2',
settings:'M3 6h4m5 0h9M3 18h10m5 0h3M12 6a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0M18 18a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0',
picture:'M3 4h18v16H3ZM4 17l5-6 4 4 3-3 5 5M17 8a1 1 0 1 1-2 0 1 1 0 1 1 2 0',
clock:'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0 M12 6v6l4 2',
refresh:'M3 11a9 9 0 0 1 15-6l3 3m0-6v6h-6m0 5a9 9 0 0 1-15 6l-3-3m0 6v-6h6',
out:'M5 19 19 5M7 5h12v12',next:'M5 12h14m-6-6 6 6-6 6',go:'m9 5 7 7-7 7',
down:'m5 9 7 7 7-7',search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0m-2 5 6 6',
close:'M5 5l14 14M5 19 19 5',plus:'M5 12h14M12 5v14',check:'M4 12l5 5L20 6',
save:'M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5',
info:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 11v6M12 7v.4',
book:'M12 6Q7 3 2 5v14q5-2 10 1 5-3 10 1V5q-5-2-10 1v14',
chat:'M3 4h18v13H10l-6 4v-4H3ZM7 10h.1M12 10h.1M17 10h.1',
user:'M3 21v-1q0-7 9-7t9 7v1M16 6a4 4 0 1 1-8 0 4 4 0 0 1 8 0'};
const icon=n=>'<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="'+paths[n]+'"/></svg>';

const pop=$('pop'),portal='<a class="link" href="https://portalakademik-mhs.ulm.ac.id/Presensi" target="_blank" rel="noreferrer">Portal Akademik '+icon('out')+'</a>';
$('close').innerHTML=icon('close');$('close').onclick=()=>pop.close();
pop.addEventListener('click',e=>{if(e.target===pop&&!(e.clientX>=pop.getBoundingClientRect().left&&e.clientX<=pop.getBoundingClientRect().right&&e.clientY>=pop.getBoundingClientRect().top&&e.clientY<=pop.getBoundingClientRect().bottom))pop.close()});
function show(title,html){$('popTitle').textContent=title;$('content').innerHTML=html;if(!pop.open)pop.showModal()}

const titles=['Ringkasan','Aktivitas','Presensi','Riwayat','Pengaturan'],urls=titles.map(x=>'#'+x.toLowerCase());
one('nav').innerHTML=titles.slice(0,4).map((n,i)=>'<a href="'+urls[i]+'">'+icon(['home','calendar','attendance','history'][i])+n+'</a>').join('');
one('.gear').innerHTML=icon('settings');
const esc = (v) =>
    String(v ?? "").replace(
      /[&<>"']/g,
      (c) =>
        ({
          "&": "&amp;",
          "<": "&lt;",
          ">": "&gt;",
          '"': "&quot;",
          "'": "&#39;",
        })[c],
    );

const fragment=location.hash.slice(1);
const key=/^[\w-]{40,64}$/.test(fragment)?fragment:sessionStorage.getItem('key');
if(key)sessionStorage.setItem('key',key);
if(!urls.includes(location.hash))history.replaceState(null,'','/#ringkasan');
let D,page=0,sample=false,dirty=false,pending=false,timer,notice,receivedAt,active,activities,attendance;
async function api(action, options) {
  const resp = await fetch("/api", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Local-Key": key },
    body: JSON.stringify({ action, options }),
  });
  const data = await resp.json();
  if (!resp.ok)
    throw Error(
      data.error || "Buka kembali tautan privat dari terminal.",
    );
  return data;
}
const badge=s=>{if(s==="Baru")return '<span class="boom">BARU!</span>';if(s==="Terlewat")return '<span class="stamped">Terlewat</span>';let [tone,glyph]=({Terbuka:['gold','clock'],Baru:['gold','plus'],Diubah:['','calendar'],Terlewat:['miss','close'],Hadir:['done','check'],Dikumpulkan:['done','check'],Selesai:['done','check'],Sakit:['gray','info'],'Tanpa tenggat':['gray','book'],Dikonfirmasi:['done','check']})[s]||['','clock'];return '<span class="badge '+tone+'">'+icon(glyph)+esc(s)+'</span>'};
const item=(k,i,t,s,desc,ic,extra='')=>'<button class="row" data-row="'+k+'-'+i+'"><span class="sym">'+icon(ic)+'</span><span><span class="flex"><span class="title">'+t+'</span>'+badge(s)+'</span><small>'+desc+'</small>'+extra+'</span>'+icon('go')+'</button>';
const heading=(t,a='')=>'<div class="section split"><h2>'+t+'</h2>'+a+'</div>';
const exportBtn=(n,label='Ekspor CSV')=>'<button class="quiet" data-export="'+n+'">'+icon('save')+label+'</button>';

const now=()=>Date.parse(D.now)+(sample?0:Date.now()-receivedAt);
const date=(s,opts={day:'numeric',month:'short',year:'numeric',hour:'2-digit',minute:'2-digit'})=>
 Number.isFinite(new Date(s||'').getTime())?new Intl.DateTimeFormat('id-ID',{timeZone:D.zone,...opts}).format(new Date(s)).replace(/(\d\d)\.(\d\d)/,'$1:$2'):'—';
const time=s=>date(s,{hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
const short=s=>date(s,{day:'numeric',month:'short'});
const latest=()=>D.history[0]?.time||[D.meetingTime,D.courseTime].filter(Boolean).sort().pop();
const blank=msg=>'<div class="blank">'+msg+'</div>';
const deadline=r=>r.due||r.closes||r.cutoff;
const due=r=>Date.parse(deadline(r))||Infinity;
const title=r=>r.name||r.title||'Aktivitas';
const state=r=>r.done?'Dikumpulkan':!deadline(r)?'Tanpa tenggat':due(r)<now()?'Lewat tenggat':r.modtype==='quiz'?'Belum dikerjakan':'Belum selesai';
const meetState=r=>r.confirmed?'Dikonfirmasi':({open:'Terbuka',upcoming:'Mendatang',missed:'Terlewat',done:r.status||'Tercatat',recheck:'Periksa ulang'})[r.window]||'Tanpa jadwal';
const kind=r=>({new:'Baru',changed:'Diubah',removed:'Dihapus'})[r.kind]||r.kind||'Diubah';
const fieldName=f=>({due:'Tenggat',opens:'Mulai',closes:'Selesai',window:'Jadwal',status:'Status',name:'Nama',title:'Judul',course:'Mata kuliah',section:'Bagian',modtype:'Jenis',cutoff:'Batas akhir',submission:'Pengumpulan',grading:'Penilaian',completion:'Penyelesaian'})[f]||f;
const valueLabels=new Map(Object.entries({open:'Terbuka',upcoming:'Mendatang',done:'Selesai',missed:'Terlewat',recheck:'Periksa ulang',unknown:'Belum diketahui',assign:'Tugas',quiz:'Kuis',resource:'Berkas',page:'Halaman',book:'Buku',url:'Tautan','Submitted for grading':'Sudah dikumpulkan','No submissions have been made yet':'Belum dikumpulkan','Not graded':'Belum dinilai',Graded:'Sudah dinilai'}));
const localValue=(v,f)=>['window','modtype','submission','grading','completion'].includes(f)?valueLabels.get(v)??v:v;
const fmtValue=(v,f)=>typeof v==='string'&&/^\d{4}-\d\d-\d\dT/.test(v)?date(v):String(v??'—');
const lastChanges=()=>D.history.length?D.changes.filter(r=>Date.parse(r.at)===Date.parse(D.history[0].time)):D.changes;
function toast(msg){
 clearTimeout(notice);$('toast').textContent=msg;$('toast').hidden=false;
 notice=setTimeout(()=>$('toast').hidden=true,6000);
}
function drain(){
 const arc=$('remaining');if(!arc||!active)return;
 const end=Date.parse(active.closes),start=Date.parse(active.opens),left=end-now();
 const n=Math.max(0,Math.ceil(left/60000));
 $('left').textContent=Number.isFinite(n)?Math.floor(n/60)+':'+String(n%60).padStart(2,'0'):'—';
 $('left').classList.toggle('long',n>=600);
 arc.style.strokeDashoffset=String(end>start?180*(1-Math.min(1,Math.max(0,left/(end-start)))):180);
}
function urgent(){
 if(!active)return '';
 return '<article class="urgent"><div>'+badge(meetState(active))+'<h2>'+esc(active.course)+'</h2><p>'+esc(active.meeting)+'<span>'+(active.closes?'Tutup pukul '+time(active.closes):'Buka portal untuk detail')+'</span></p></div><div class="clock"><div><strong id="left"></strong><em>jam lagi</em></div><button class="primary" data-row="2-'+attendance.indexOf(active)+'">Buka presensi</button></div></article>';
}
function changeRows(rows){
 return rows.map(r=>item(3,D.changes.indexOf(r),esc(r.label),kind(r),(r.field?esc(fieldName(r.field))+' · ':'')+date(r.at),'changes',r.field?'<span class="diff"><del>'+esc(fmtValue(r.old,r.field))+'</del>'+icon('next')+'<ins>'+esc(fmtValue(r.new,r.field))+'</ins></span>':'')).join('');
}
function overview(){
 const days=D.prefs.LOOKAHEAD_DAYS,soon=activities.filter(r=>!r.done&&due(r)>=now()&&due(r)<=now()+days*86400000);
 const changes=lastChanges(),stats=[['aktivitas',soon.length,'Tenggat '+days+' hari'],['presensi',attendance.filter(r=>r.window==='missed').length,'Presensi terlewat'],['riwayat',changes.length,'Perubahan terbaru']];
 return urgent()+'<div class="summary">'+stats.map(([id,n,t])=>'<a href="#'+id+'"><b class="'+(n>=100?'long':'')+'">'+n+'</b><span>'+t+'</span></a>').join('')+'</div>'+
 heading('Perubahan terakhir','<a class="mini" href="#riwayat">Lihat riwayat '+icon('go')+'</a>')+
 (changeRows(changes)||blank(latest()?'Tidak ada perubahan pada pemeriksaan terakhir.':'Belum ada data. Masuk ke SIMARI dari Pengaturan atau pilih data contoh.'));
}
function filtered(){
 const q=$('q').value.trim().toLowerCase(),status=$('filter').value;
 return activities.filter(r=>(!status||state(r)===status)&&[title(r),r.course,r.section,r.modtype].join(' ').toLowerCase().includes(q));
}
function tasks(){
 return '<div class="tools"><input id="q" type="search" placeholder="Cari aktivitas atau mata kuliah" aria-label="Cari aktivitas"><select id="filter" aria-label="Status aktivitas"><option value="">Semua status</option>'+[...new Set(activities.map(state))].map(t=>'<option>'+t+'</option>').join('')+'</select>'+exportBtn(1)+'</div><div id="count" class="meta" role="status"></div><div id="results"></div>';
}
function update(){
 const rows=filtered();$('count').textContent=rows.length+' aktivitas';
 $('results').innerHTML=rows.map(r=>item(1,activities.indexOf(r),esc(title(r)),state(r),esc(r.course||'Moodle')+(deadline(r)?' · '+date(deadline(r)):''),'book')).join('')||blank('Tidak ada aktivitas yang sesuai.');
 one('.flow').scrollTop=0;
}
function meetings(){
 const row=r=>item(2,attendance.indexOf(r),esc(r.meeting||'Presensi'),meetState(r),esc(r.course)+' · '+date(r.opens)+(r.closes?' – '+time(r.closes):''),'attendance');
 const next=attendance.filter(r=>['open','upcoming'].includes(r.window)&&r!==active);
 const past=attendance.filter(r=>r!==active&&!next.includes(r)).reverse();
 return urgent()+heading('Mendatang')+(next.map(row).join('')||blank('Tidak ada jadwal berikutnya.'))+
 heading('Riwayat presensi',exportBtn(2))+(past.map(row).join('')||blank('Belum ada riwayat.'))+
 (D.diagnostics?blank(esc(D.diagnostics.note)):'');
}
function historyPage(){
 const grouped=new Map();
 for(const r of D.changes){
  const k=Date.parse(r.at);if(!grouped.has(k))grouped.set(k,[]);grouped.get(k).push(r);
 }
 const entries=D.history.map(r=>{
  const k=Date.parse(r.time),rows=grouped.get(k)||[];grouped.delete(k);
  return '<article>'+heading(date(r.time),badge(r.errors.length?'Tidak lengkap':'Selesai'))+'<p>'+esc([...r.summary,...r.errors].join(' · ').replace(/(\d+) courses?, (\d+) activities read/g,'$1 mata kuliah, $2 aktivitas').replace(/(\d+) class(?:es)?, (\d+) meetings read/g,'$1 kelas, $2 pertemuan'))+'</p>'+(changeRows(rows)||'<p>'+Number(r.changes)+' perubahan</p>')+'</article>';
 }).join('');
 const other=[...grouped.values()].flat();
 return '<div class="history">'+(entries||blank('Belum ada pemeriksaan.'))+(other.length?heading('Perubahan lainnya')+changeRows(other):'')+'</div><div class="export">'+exportBtn(3,'CSV perubahan')+exportBtn(4,'CSV pemeriksaan')+'</div>';
}
function side(){
 const next=attendance.find(r=>r.window==='upcoming'),first=activities.find(r=>!r.done&&due(r)>=now()&&deadline(r));
 const act=(a,t)=>sample?'':'<button class="mini" data-act="'+a+'">'+t+'</button>';
 const link='<a href="#pengaturan">Pengaturan '+icon('settings')+'</a>';
 return [
 '<h2>'+(D.paused?'Perlu masuk':D.due?'Jadwal berikutnya':'Pemeriksaan manual')+'</h2><p>'+(D.paused?'Masuk kembali ke SIMARI.':D.due?date(D.due):'Jadwal otomatis nonaktif.')+'</p>'+(first?'<p class="optional">Tenggat terdekat · '+esc(title(first).slice(0,85))+' · '+short(deadline(first))+'</p>':'')+(!D.saved&&!sample?act('login','Masuk SIMARI'):link),
 (D.courseParser===false&&!sample?'<p class="optional">Pemindai Moodle memerlukan beautifulsoup4. Jalankan Saka.bat saat daring.</p>':'')+'<h2>'+activities.length+' aktivitas</h2><p>Terakhir diperiksa · '+date(D.courseTime)+'</p><a href="https://elearning.ulm.ac.id/my/" target="_blank" rel="noreferrer">Moodle '+icon('out')+'</a>'+act('elearning','Periksa aktivitas'),
 '<h2>Pertemuan berikutnya</h2><p>'+(next?esc(next.course)+' · '+date(next.opens):'Belum ada jadwal.')+'</p>'+portal+act('presensi','Periksa presensi'),
 '<h2>Hasil pemeriksaan</h2><p>'+D.history.length+' pemeriksaan tersimpan.</p><p>'+esc(D.history[0]?.errors[0]||'')+'</p>'+link,''
 ][page];
}

function hhmm(m) {
  return [Math.floor(m / 60), m % 60]
    .map((n) => String(n).padStart(2, "0"))
    .join(":");
}
function windowRow(start, end) {
  return (
    '<div class="slot"><label>Mulai<input type="time" required value="' +
    hhmm(start) +
    '"></label><label>Sampai<input type="time" required value="' +
    hhmm(end % 1440) +
    '"></label><button class="mini" type="button" data-act="removeSlot" aria-label="Hapus rentang">x</button></div>'
  );
}
function minutes(input) {
  if (!input.value) return -1;
  const [h, m] = input.value.split(":").map(Number);
  return 60 * h + m;
}


function settings(){
 if(sample)return blank('Data contoh hanya untuk dibaca. <button class="dark" data-act="demo">Kembali ke data lokal</button>');
 const p=D.prefs;
 const lock=k=>D.locked.includes(k)?'disabled':'';
 const ctrl=(t,input)=>'<label class="ctrl">'+t+input+'</label>';
 const box=(k,t)=>ctrl(t,'<input type="checkbox" name="'+k+'" '+(p[k]?'checked':'')+' '+lock(k)+'>');
 const num=(k,t,max)=>ctrl(t,'<input type="number" required min="1" max="'+max+'" name="'+k+'" value="'+Number(p[k])+'" '+lock(k)+'>');
 const select=(k,t,opts)=>ctrl(t,'<select name="'+k+'" '+lock(k)+'>'+Object.entries(opts).map(([v,n])=>'<option value="'+v+'" '+(String(p[k])===v?'selected':'')+'>'+n+'</option>').join('')+'</select>');
 const interval=(k,t,ns)=>select(k,t,Object.fromEntries(ns.map(n=>[n,n?n+' menit':'Jadwal biasa'])));
 const secret=(k,t)=>ctrl(t,'<input type="password" autocomplete="new-password" name="'+k+'" placeholder="'+(D.configured[k]?'Tersimpan · kosongkan untuk tetap memakai':'Belum diatur')+'" '+lock(k)+'>')+(D.configured[k]&&!lock(k)?box('remove-'+k,'Hapus '+t.toLowerCase()+' tersimpan'):'');
 const group=(title,ic,body,open=false)=>'<details '+(open?'open':'')+'><summary>'+icon(ic)+title+icon('go')+'</summary><div class="group">'+body+'</div></details>';
 const button=(k,t)=>'<button type="button" class="mini" data-act="'+k+'">'+t+'</button>';
 return '<form id="prefs" novalidate>'+
 group('Pemeriksaan otomatis','history',
 box('schedule','Jalankan sesuai jadwal')+interval('interval','Periksa setiap',[5,10,15,30,60,120,180,360])+
 box('restrict_hours','Batasi jam pemeriksaan')+'<div id="hourRanges" '+(p.restrict_hours?'':'hidden')+'><div id="windows">'+p.windows.map(w=>windowRow(...w)).join('')+'</div>'+button('addSlot','+ Tambah rentang waktu')+'<small>Zona waktu '+esc(D.zone)+'. Untuk tengah malam gunakan 00:00 sebagai waktu akhir.</small></div>'+
 box('weekdays','Batasi hari pemeriksaan')+'<div class="days" id="weekFilter" '+(p.weekdays?'':'hidden')+'>'+['Sen','Sel','Rab','Kam','Jum','Sab','Min'].map((t,i)=>'<button type="button" data-day="'+i+'" aria-pressed="'+p.days.includes(i)+'">'+t+'</button>').join('')+'</div>'+
 '<small>Biarkan jendela terminal terbuka. Untuk menjeda tanpa menghapus jadwal, matikan “Jalankan sesuai jadwal” lalu simpan.</small>'+
 button('clearSchedule','Hapus jadwal'),true)+
 group('Akun SIMARI','user','<small>'+(D.saved?'Sesi tersimpan. ':'Belum ada sesi. ')+'Kredensial disimpan di berkas .env lokal tanpa enkripsi.</small>'+secret('SIMARI_USERNAME','Nama pengguna / NIM')+secret('SIMARI_PASSWORD','Kata sandi')+button('login','Masuk manual')+button('forget','Hapus sesi'),!D.saved||D.paused)+
 group('Pembelajaran daring','book',box('CHECK_ELEARNING','Periksa pembelajaran daring')+select('ELEARNING_SOURCE','Sumber tenggat',{auto:'Otomatis',calendar:'Kalender',courses:'Mata kuliah'})+select('COURSES','Cakupan',{inprogress:'Semester ini',all:'Semua'})+secret('ELEARNING_ICAL_URL','URL ekspor kalender')+num('LOOKAHEAD_DAYS','Hari ke depan di ringkasan',180))+
 group('Presensi','attendance',box('CHECK_PRESENSI','Periksa jadwal presensi')+box('auto_hadir','Tandai Hadir otomatis setelah saya mengonfirmasi pertemuan')+'<small>Eksperimental. Konfirmasi satu pertemuan mulai 15 menit sebelum dibuka. Berlaku 30 menit. Verifikasi hasil di portal.</small>'+box('open_portal','Buka portal saat presensi dibuka')+interval('presensi_interval','Pemeriksaan tambahan',[0,5,10,15,30,60])+portal)+
 group('Notifikasi','changes',box('NOTIFY','Notifikasi komputer')+box('deadlines','Tenggat dan pengingat')+num('NOTIFY_HOURS','Ingatkan berapa jam sebelumnya',168)+box('attendance','Presensi dibuka')+box('updates','Perubahan materi, pengumpulan, dan nilai')+box('failures','Kegagalan pemeriksaan atau masuk'))+
 group('Discord','chat',box('discord','Kirim notifikasi ke Discord')+secret('DISCORD_WEBHOOK_URL','URL webhook')+button('test','Kirim pesan uji'))+
 '<div class="save split"><button type="submit" class="dark">Simpan pengaturan</button>'+button('discard','Batalkan perubahan')+'<small id="msg" role="status">'+(D.locked.length?'Sebagian opsi dikunci oleh lingkungan.':'')+'</small></div></form>';
}
function options() {
  const data = {};
  for (const input of document.querySelectorAll("#prefs [name]:enabled")) {
    const k = input.name;
    if (k.startsWith("remove-")) {
      if (input.checked) data[k.slice(7)] = null;
      continue;
    }
    if (input.type === "password") {
      if (input.value) data[k] = input.value;
      continue;
    }
    if(!input.validity.valid){input.closest('details').open=true;input.reportValidity();return;}
    data[k] =
      input.type === "checkbox"
        ? input.checked
        : typeof D.prefs[k] === "number"
          ? Number(input.value)
          : input.value;
  }
  if (data.restrict_hours) {
    data.windows = [...document.querySelectorAll(".slot")].map((row) => {
      const [from, until] = row.querySelectorAll("input");
      return [minutes(from), minutes(until) || 1440];
    });
  }
  if (data.weekdays)
    data.days = [...document.querySelectorAll(".days [aria-pressed=true]")].map((x) =>
      Number(x.dataset.day),
    );
  return data;
}

document.addEventListener('input',e=>{
 if(!e.target.closest('#prefs'))return;
 dirty=true;$('msg').textContent='Belum disimpan';
 if(e.target.name==='restrict_hours')$('hourRanges').hidden=!e.target.checked;
 if(e.target.name==='weekdays')$('weekFilter').hidden=!e.target.checked;
});
document.addEventListener('submit',e=>{
 e.preventDefault();if(e.target.id!=='prefs'||sample)return;
 const obj=options();if(obj)act('save',obj);
});

function orbit(){
 const hero=one('.urgent'),stats=one('.summary');
 if(hero||stats){
 const orbit=document.createElement('div');orbit.className='orbit';
 (hero||stats).before(orbit);if(hero){
 orbit.append(hero);
 const clock=hero.querySelector('.clock');
 clock.firstElementChild.insertAdjacentHTML('afterbegin','<svg viewBox="0 0 100 100" aria-hidden="true"><circle cx="50" cy="50" r="44"/><circle id="remaining" cx="50" cy="50" r="44" pathLength="180" stroke-dasharray="180" transform="rotate(-90 50 50)"/></svg>');
 drain()
 }
 if(stats)orbit.append(stats)
 }
 const sync=one('header .sync');sync.querySelector('button').innerHTML=icon('refresh')+'<span>Periksa<br>sekarang</span>';
 one('.dock').append(one('.gear'));
 window.fitTube?.disconnect();window.fitTube=new ResizeObserver(route);
 [one('#shell'),one('.sheet'),one('.orbit'),one('#run'),one('aside')].filter(Boolean).forEach(e=>fitTube.observe(e));
 route()
}
function route(){
 const w=innerWidth,h=innerHeight,X=n=>Math.round(w*n/100),Y=n=>Math.round(h*n/100);
 const center=e=>{const r=e.getBoundingClientRect();return [Math.round(r.x+r.width/2),Math.round(r.y+r.height/2)]};
 const end=center($('run')),box=one('.sheet').getBoundingClientRect(),ring=one('.clock>div');
 const C=(a,b,c,d,e,f)=>' C'+[X(a),Y(b),X(c),Y(d),X(e),Y(f)].join(' ');
 const A=(a,b,c,d)=>' C'+[X(a),Y(b),X(c),Y(d),...end].join(' ');
 let path='M'+(ring?center(ring):[Math.round(box.left+30),Math.round(box.top+24)]),front='';
 if(w<1024){
 path='M-25 48 C'+[X(20),-12,X(44),145,X(64),52].join(' ')+' S'+[X(81),28,...end].join(' ');
 }else{
 if(page===0){
 let prev=ring?center(ring):[box.left,box.top];
 for(const stat of document.querySelectorAll('.summary a')){
 const [x,y]=center(stat),mid=(prev[0]+x)/2;
 path+=' C'+[mid,prev[1],mid,y,x,y].join(' ');prev=[x,y]
 }
 path+=C(64,31,65,79,82,75);
 front='M'+X(82)+' '+Y(75)+C(103,60,103,43,96,32)+A(91,24,88,17)
 }else if(page===1){
 path+=C(29,50,47,4,63,24)+C(75,39,54,68,58,72);
 front='M'+X(58)+' '+Y(72)+C(80,104,105,84,99,46)+A(97,33,81,29)
 }else if(page===2){
 path+=C(31,34,39,88,22,83);
 front='M'+X(22)+' '+Y(83)+C(-3,77,-1,29,15,20)+C(27,13,27,34,42,33)+A(63,33,78,11)
 }else if(page===3){
 const t=one('.history').getBoundingClientRect();path='M'+[t.left+15,box.bottom-42]+' C'+[t.left+15,box.bottom+52,X(52),box.bottom+36,X(56),Math.round(box.bottom-50)].join(' ');
 front='M'+X(56)+' '+Math.round(box.bottom-50)+C(68,50,77,91,92,60)+C(98,46,85,32,93,22)+A(96,17,98,12)
 }else{
 path+=C(39,43,52,8,66,26)+C(86,55,53,67,69,88);
 front='M'+X(69)+' '+Y(88)+C(91,112,117,82,87,52)+A(67,34,78,15)
 }
 }
 if(front)path+=front.slice(front.indexOf(' C'));for(const [id,d] of [['rear',path],['near',front]]){
 const el=$(id);el.style.display=d?'block':'none';
 for(const part of el.children)part.setAttribute('d',d)
 }
}
function render(){
 if(!D)return;
 activities=[...D.courses].sort((a,b)=>Number(a.done)-Number(b.done)||due(a)-due(b));
 attendance=[...D.meetings].sort((a,b)=>String(a.opens).localeCompare(String(b.opens)));
 active=attendance.find(r=>r.window==='open'&&(!r.closes||Date.parse(r.closes)>now()));
 const today=date(now(),{weekday:'short',day:'numeric',month:'short',year:'numeric'});
 const label=sample?'Data contoh · Kembali': 'Data lokal · Lihat contoh';
 if(pop.open)pop.close();page=Math.max(0,urls.indexOf(location.hash));$('shell').dataset.p=page;one('.ghost').textContent=titles[page].toUpperCase();document.title=titles[page]+' | Saka';
 document.querySelectorAll('nav a,.gear').forEach((el,i)=>i===page?el.setAttribute('aria-current','page'):el.removeAttribute('aria-current'));
 $('main').innerHTML='<div class="head"><div><h1>'+titles[page]+'</h1><button data-act="demo" class="mode '+(sample?'sample':'')+'">'+today+' · '+label+'</button></div>'+('<div class="sync"><small>Terakhir diperiksa <b>'+time(latest())+' '+esc(D.zone==='Asia/Makassar'?'WITA':D.zone)+'</b></small><button class="dark" id="run" aria-label="Periksa sekarang" title="Periksa sekarang">'+icon('refresh')+'Periksa sekarang</button></div>')+'</div>'+[overview,tasks,meetings,historyPage,settings][page]();
 const wrap=document.createElement('div');wrap.className='sheet';const list=[...$('main').children].filter(e=>!e.matches('.head,.summary,.urgent,.note'));if(list.length){list[0].before(wrap);wrap.append(...list)}
 one('.head').insertAdjacentHTML('beforebegin','<div class="trim">'+('0'+(page+1)+' / 05')+' &nbsp; ✦ &nbsp; '+(sample?'CONTOH':D.busy?'MEMERIKSA':D.paused?'MASUK ULANG':'SIMARI')+'</div>');
 if(page===3)wrap.insertAdjacentHTML('beforebegin','<div class="bigtime" aria-hidden="true">'+time(latest())+'</div>');
 $('side').innerHTML=side();if(page===1){$('q').oninput=update;$('filter').onchange=update}
 one('.head #run').dataset.act='check';
 const sync=one('.head .sync');one('header .sync')?.remove();one('header').append(sync);
 const flow=document.createElement('div');flow.className='flow';flow.tabIndex=0;flow.setAttribute('role','region');flow.setAttribute('aria-label',titles[page]);
 flow.append(...wrap.children);wrap.append(flow);if(page===1)update();
 const tools=flow.querySelector('.tools,.export');if(tools)flow.before(tools);
 if(page===2){
 const btn=flow.querySelector('[data-export]');
 const bar=document.createElement('div');bar.className='presExport';bar.append(btn);flow.before(bar);
 }
 function hintScroll(){
 flow.classList.toggle('past',flow.scrollTop>1);
 flow.classList.toggle('more',flow.scrollHeight-flow.clientHeight-flow.scrollTop>1);
 }
 flow.addEventListener('scroll',hintScroll,{passive:true});
 window.watchFlow?.disconnect();window.watchFlow=new ResizeObserver(hintScroll);watchFlow.observe(flow);for(const el of flow.children)watchFlow.observe(el);hintScroll();orbit();busyState()
}


function detail(k,i){
 if(k===3){
  const r=D.changes[i];
  return show(r.label,badge(kind(r))+'<p>'+date(r.at)+' · '+esc(fieldName(r.field))+'</p><p>'+esc(fmtValue(r.old,r.field))+' → '+esc(fmtValue(r.new,r.field))+'</p>');
 }
 if(k===1){
  const r=activities[i];let link='';
  try{
   const u=new URL(r.url);
   if(!sample&&u.origin==='https://elearning.ulm.ac.id'&&/^\/mod\/[a-z0-9_]+\/view\.php$/.test(u.pathname)&&/^\?id=\d+$/.test(u.search))
    link='<a class="dark" rel="noreferrer" target="_blank" href="'+esc(u.href)+'">Buka di Moodle</a>';
  }catch{}
  return show(title(r),badge(state(r))+[r.course,r.section,localValue(r.submission,"submission"),localValue(r.grading,"grading"),deadline(r)&&date(deadline(r))].filter(Boolean).map(t=>'<p>'+esc(t)+'</p>').join('')+link);
 }
 const r=attendance[i];
 let control='';
 if(!sample&&r.checkin_key){
  control=r.attempted?'<p>Sudah dicoba. Periksa hasil di portal.</p>':'<button class="dark" id="permit" '+(D.busy?'disabled':'')+'>'+(r.confirmed?'Batalkan konfirmasi':'Saya hadir · Konfirmasi')+'</button>';
 }
 show(r.meeting,'<p>'+esc(r.course)+'</p>'+badge(meetState(r))+'<p>'+esc(r.topic||r.status)+'</p><p>'+date(r.opens)+' – '+date(r.closes)+'</p><div class="actions">'+portal+control+'</div>');
 if($('permit'))$('permit').onclick=()=>{
  if(!r.confirmed&&!confirm('Saya hadir di '+r.course+', '+r.meeting+'. Coba tandai Hadir satu kali saat diizinkan? Konfirmasi sebelumnya akan diganti.'))return;
  pop.close();act(r.confirmed?'cancelMeeting':'confirmMeeting',{key:r.checkin_key});
 };
}
function csv(k){
 const rows=k===1?[['Aktivitas','Mata kuliah','Tenggat','Status'],...filtered().map(r=>[title(r),r.course,deadline(r),state(r)])]:
 k===2?[['Mata kuliah','Pertemuan','Mulai','Selesai','Status'],...attendance.map(r=>[r.course,r.meeting,r.opens,r.closes,meetState(r)])]:
 k===3?[['Waktu','Nama','Jenis','Kolom','Sebelum','Sesudah'],...D.changes.map(r=>[r.at,r.label,kind(r),fieldName(r.field),localValue(r.old,r.field),localValue(r.new,r.field)])]:
 [['Waktu','Ringkasan','Perubahan','Kesalahan'],...D.history.map(r=>[r.time,r.summary.join(' · '),r.changes,r.errors.join(' · ')])];
 const cell=v=>{let s=String(v??'');if(/^\s*[=+@-]/.test(s))s="'"+s;return '"'+s.replaceAll('"','""')+'"'};
 const url=URL.createObjectURL(new Blob(['\ufeff'+rows.map(r=>r.map(cell).join(',')).join('\r\n')],{type:'text/csv;charset=utf-8'}));
 const a=document.createElement('a');a.href=url;a.download='Saka-'+['','aktivitas','presensi','perubahan','pemeriksaan'][k]+'.csv';a.click();setTimeout(()=>URL.revokeObjectURL(url),3000);
}
function busyState(){
 if(!$('run'))return;
 const busy=!!(pending||D.busy);
 $('run').disabled=busy;
 $('run').querySelector('span').innerHTML=busy?'Sedang<br>memeriksa':sample?'Muat<br>contoh':'Periksa<br>sekarang';
 for(const b of document.querySelectorAll('[data-act="login"],[data-act="test"],[data-act="forget"],[data-act="presensi"],[data-act="elearning"],[data-act="clearSchedule"],#prefs [type=submit]'))b.disabled=busy;
}
let version=0;
async function refresh(force=false,mode=sample){
 const id=++version;clearTimeout(timer);
 try{
  const next=await api(mode?'demo':'report');
  if(id!==version)return;
  const prev=D;
  if(!force&&D&&(dirty||pop.open||page===4||document.activeElement?.matches('#q,#filter'))){
   if(D.busy&&!next.busy&&next.message)toast(next.message);D.busy=next.busy;busyState();return;
  }
  D=next;sample=mode;receivedAt=Date.now();
  const changed=force||!prev||['busy','message','due','paused','courseTime','meetingTime','saved'].some(k=>D[k]!==prev[k])||
   D.history[0]?.time!==prev.history[0]?.time||D.now.slice(0,16)!==prev.now.slice(0,16);
  if(changed){
   const query=$('q')?.value,status=$('filter')?.value,offset=one('.flow')?.scrollTop;
   render();
   if(!force&&$('q')&&query!=null){$('q').value=query;$('filter').value=status;update()}
   if(!force&&offset)one('.flow').scrollTop=offset;
  }
  if(prev?.busy&&!D.busy&&D.message)toast(D.message);
 }catch(e){
  toast(e.message);
  if(!D)$('main').innerHTML=blank('Buka ulang tautan privat dari terminal Saka.');
 }finally{
  if(id===version)timer=setTimeout(()=>refresh(),D?.busy?1500:20000);
 }
}
async function act(action,options){
 if(pending||!D)return;
 if(action==='discard'){dirty=false;render();return}
 if(action!=='save'&&dirty&&!confirm('Buang perubahan pengaturan yang belum disimpan?'))return;
 if(action==='demo'){dirty=false;return refresh(true,!sample)}
 if(sample){if(action==='check')return refresh(true);return}
 if(action==='clearSchedule'&&!confirm('Hapus jadwal tersimpan sekarang? Hari, jam, interval, dan pemeriksaan tambahan presensi akan diatur ulang. Konfirmasi Hadir yang aktif tetap berlaku.'))return;
 if(action==='forget'&&!confirm('Hapus sesi tersimpan? Kredensial dan profil peramban tetap ada.'))return;
 if(action==='test'&&!confirm('Kirim pesan uji ke Discord yang tersimpan?'))return;
 pending=true;busyState();version++;clearTimeout(timer);
 try{
  await api(action,options);
  dirty=false;
  await refresh(true);
  if(action==='save')toast('Pengaturan disimpan.');
  else if(!D.busy&&D.message)toast(D.message);
 }catch(e){toast(e.message);timer=setTimeout(()=>refresh(),5000)}
 finally{pending=false;busyState()}
}
document.addEventListener('click',e=>{
 const link=e.target.closest('a[href^="#"]');
 if(link&&pop.open)pop.close();
 const b=e.target.closest('button');if(!b||!D)return;
 const {act:a,day,row,export:n}=b.dataset;
 if(row)return detail(...row.split('-').map(Number));
 if(n)return csv(Number(n));
 if(day!==undefined||a==='addSlot'||a==='removeSlot'){
  if(day!==undefined)b.setAttribute('aria-pressed',b.getAttribute('aria-pressed')!=='true');
  else if(a==='addSlot'){
   const end=minutes($('windows').lastElementChild.querySelectorAll('input')[1]);
   const start=end>0&&end<=1380?end:0;
   $('windows').insertAdjacentHTML('beforeend',windowRow(start,start+60));$('windows').lastElementChild.querySelector('input').focus();
  }else if($('windows').children.length>1)b.closest('.slot').remove();
  else return toast('Nonaktifkan batas jam untuk menghapus rentang terakhir.');
  dirty=true;$('msg').textContent='Belum disimpan';return;
 }
 if(a)act(a);
});
window.onbeforeunload=e=>{if(dirty){e.preventDefault();e.returnValue=true}};
window.onhashchange=()=>{
 if(dirty&&!confirm('Buang perubahan pengaturan yang belum disimpan?')){history.replaceState(null,'',urls[page]);return}
 dirty=false;
 const sh=$('shell');sh.classList.remove('flipping');void sh.offsetWidth;render();sh.classList.add('flipping');
 setTimeout(()=>sh.classList.remove('flipping'),470);
};
setInterval(()=>{if(active&&active.closes&&Date.parse(active.closes)<=now()&&!pop.open&&!dirty){active.window='recheck';render()}else drain()},1000);
refresh(true);
