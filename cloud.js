/* Hehe.. Cells: sync between devices (Firebase).
   The app talks to this file through window.heheCloud and never to Firebase directly.
   - Everything belongs to the signed-in Google account, under users/{uid}/... in Firestore.
   - Each line, culture, experiment, box and vial is one document holding its JSON text in "j".
     (Text, because Firestore refuses some shapes the app uses, such as empty field names and lists inside lists.)
   - Firebase keeps a copy on the device, so the app works offline; changes made offline are sent later.
   - Signed out: nothing here loads, and the app saves on this device only, as before.
   This config only says which project to use. It is not a secret: firestore.rules decides who gets in. */
(()=>{
const CONFIG={apiKey:"AIzaSyBi-vXIdpNdFlbssGM5c9HWbGqzhbYSSMs",authDomain:"hehecells.firebaseapp.com",projectId:"hehecells",
  storageBucket:"hehecells.firebasestorage.app",messagingSenderId:"22917924566",appId:"1:22917924566:web:f5f41dc95c45e426a6eb77"};
const PARTS=["lines","cultures","exps","boxes","vials","settings"],PHOTO_MAX=900*1024; // a Firestore document holds 1 MB at most
const get=(k,d)=>{try{const v=localStorage.getItem(k);return v==null?d:JSON.parse(v)}catch(e){return d}};
const put=(k,v)=>{try{localStorage.setItem(k,JSON.stringify(v))}catch(e){}};
const forget=()=>{try{Object.keys(localStorage).filter(k=>k.startsWith("cloud-")).forEach(k=>localStorage.removeItem(k))}catch(e){}};

/* On bad Wi-Fi the sign-in check could hold the start up for a minute. Give up after 4 s: the sign-in is kept and the
   app carries on from the copy on this device. */
const realFetch=window.fetch.bind(window);let starting=true;
window.fetch=(u,o)=>{const url=String(u&&u.url||u);
  if(!starting||!/(securetoken|identitytoolkit)\.googleapis\.com/.test(url)||(o&&o.signal))return realFetch(u,o);
  const c=new AbortController(),t=setTimeout(()=>c.abort(),4000);return realFetch(u,Object.assign({},o,{signal:c.signal})).finally(()=>clearTimeout(t))};

let libs=null,authP=null;
function load(){return libs||(libs=Promise.all(["app","auth","firestore"].map(m=>import(`./vendor/firebase-${m}.js`))).then(([A,U,F])=>({A,U,F,app:A.initializeApp(CONFIG)})).catch(e=>{libs=null;throw e}))}
async function auth(){const L=await load();return authP||(authP=L.U.initializeAuth(L.app,{persistence:[L.U.indexedDBLocalPersistence,L.U.browserLocalPersistence]}))}

async function signIn(){starting=false;const a=await auth(),{U}=await load(),p=new U.GoogleAuthProvider();p.setCustomParameters({prompt:"select_account"});
  const r=await U.signInWithPopup(a,p,U.browserPopupRedirectResolver);forget();put("cloud-user",{uid:r.user.uid,email:r.user.email||""});location.reload()}

let FS=null,openP=null;
async function signOut(){const L=await load();
  if(FS){try{await L.F.terminate(FS);await L.F.clearIndexedDbPersistence(FS)}catch(e){}}
  try{await L.U.signOut(await auth())}catch(e){}
  forget();location.reload()}

/* the lasting half of this sign-in, for a widget on the same device (see widgetConnect in index.html) */
async function widgetKey(){await open();const u=(await auth()).currentUser;if(!u)throw new Error("signed out");return u.refreshToken}

/* make a picture small enough for one document */
async function fit(blob){if(blob.size<=PHOTO_MAX)return blob;const bmp=await createImageBitmap(blob);
  for(const[m,q]of[[1600,.75],[1400,.7],[1200,.65],[1000,.6],[800,.5]]){const sc=Math.min(1,m/Math.max(bmp.width,bmp.height)),cv=document.createElement("canvas");
    cv.width=Math.max(1,Math.round(bmp.width*sc));cv.height=Math.max(1,Math.round(bmp.height*sc));cv.getContext("2d").drawImage(bmp,0,0,cv.width,cv.height);
    const b=await new Promise(r=>cv.toBlob(r,"image/jpeg",q));if(b&&b.size<=PHOTO_MAX)return b}
  const e=new Error("too large");e.code="too_large";throw e}

/* opens the database; null when signed out */
function open(){return openP||(openP=start())}
async function start(){const who=get("cloud-user",null);if(!who)return null;
  const L=await load(),F=L.F,a=await auth();
  const user=await new Promise(ok=>{const off=L.U.onAuthStateChanged(a,u=>{off();ok(u)})});starting=false;
  if(!user||user.uid!==who.uid){const e=new Error("signed out");e.code="signed_out";throw e}
  try{FS=F.initializeFirestore(L.app,{localCache:F.persistentLocalCache({tabManager:F.persistentMultipleTabManager()})})}catch(e){FS=F.getFirestore(L.app)}
  return adapter(F,FS,who.uid)}

function adapter(F,fs,uid){
  const ref=p=>F.doc(fs,"users",uid,...p.split("/"));
  const server={};let synced=get("cloud-synced","")===uid;
  const mirror=get("cloud-mirror",null)||{};
  const db={queued:true,live:false,older:true,onState(){},onPhotoError(){},
    collection:c=>({onSnapshot:(ok,no)=>watch(F.collection(fs,"users",uid,c),c,s=>({docs:s.docs.map(d=>({id:d.id,data:()=>JSON.parse(d.data().j)}))}),ok,no)}),
    doc:p=>({onSnapshot:(ok,no)=>watch(ref(p),p.split("/")[0],d=>({exists:d.exists(),data:()=>JSON.parse(d.data().j)}),ok,no),
      set:o=>F.setDoc(ref(p),{j:JSON.stringify(o),t:Date.now()}),delete:()=>F.deleteDoc(ref(p))})};
  /* Passes on real changes, plus the first answer from the server. Once this device has had a full copy, its own copy is
     good enough to edit offline; before that, edits wait, so a half-loaded copy can never replace the real data. */
  function watch(q,part,shape,ok,no){let first=true,wasFresh=false;
    F.onSnapshot(q,{includeMetadataChanges:true},s=>{const cached=s.metadata.fromCache,none=s.docs?s.empty:!s.exists();
      server[part]=!cached;db.live=PARTS.every(k=>server[k]);
      if(db.live&&!synced){synced=true;put("cloud-synced",uid)}
      const had=part==="settings"?!!mirror.settings:Object.keys(mirror[part]||{}).length>0;
      if(cached&&none&&(first&&had||!synced)){db.onState();return} // this device's copy is missing, not empty
      const fresh=!cached||(synced&&!(part==="settings"&&none)),changed=first||!s.docs||s.docChanges().length>0||(fresh&&!wasFresh);
      first=false;wasFresh=wasFresh||fresh;
      if(changed)ok(Object.assign(shape(s),{metadata:{fromCache:!fresh}}));db.onState()},no)}
  F.waitForPendingWrites(fs).then(()=>{db.older=false;db.onState()},()=>{});

  const urls=new Map(),ready=new Map(),photo=id=>F.doc(fs,"users",uid,"photos",id);
  const blob=async id=>{let d;try{d=await F.getDocFromCache(photo(id))}catch(e){d=await F.getDoc(photo(id))}
    if(!d.exists())throw new Error("no such photo");const v=d.data();return new Blob([v.b.toUint8Array()],{type:v.type||"image/jpeg"})};
  const assets={blob,known:id=>ready.get(id)||"",
    url(id){if(!urls.has(id))urls.set(id,blob(id).then(b=>{const u=URL.createObjectURL(b);ready.set(id,u);return u},e=>{urls.delete(id);throw e}));return urls.get(id)},
    async upload(b){const s=await fit(b),id=Date.now().toString(36)+Math.random().toString(36).slice(2,9);
      const bytes=F.Bytes.fromUint8Array(new Uint8Array(await s.arrayBuffer()));
      F.setDoc(photo(id),{type:s.type||"image/jpeg",size:s.size,t:Date.now(),b:bytes}).catch(e=>db.onPhotoError(e));return{id}},
    async delete(id){const u=ready.get(id);ready.delete(id);urls.delete(id);if(u)URL.revokeObjectURL(u);F.deleteDoc(photo(id)).catch(e=>db.onPhotoError(e))},
    async list(){const r=(await F.getAggregateFromServer(F.collection(fs,"users",uid,"photos"),{n:F.count(),bytes:F.sum("size")})).data();
      return{usage:{bytes:r.bytes||0,files:r.n,maxBytes:1024*1048576}}}};
  return{db,assets}}

window.heheCloud={account:get("cloud-user",null),signIn,signOut,open,widgetKey};
})();
