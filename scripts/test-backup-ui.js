'use strict';
const assert = require('assert'), fs = require('fs'), vm = require('vm'), path = require('path');
const source = fs.readFileSync(path.join(__dirname, '../overlay/var/www/ng/controllers.js'), 'utf8');
const start = source.indexOf(".controller('CtrlBackup'");
const end = source.indexOf('\nfunction GetDateTime()', start);
const ctrlSlice = source.slice(start, end);
assert(!/\.finally\s*\(/.test(ctrlSlice), 'CtrlBackup must not call .finally() (absent in AngularJS 1.1.5 $q)');
let factory, confirmation;
const requests = [], timers = [], messages = [], syncs = [];
const scope = {bsConfirm: (message, callback) => { confirmation = callback; }, syncDelay: (...args) => syncs.push(args)};
const window = {location:{href:''}};
const moduleStub = {controller: (name, fn) => { factory = fn; return moduleStub; }};
// Mirror AngularJS 1.1.5 $q promises: .then / .success / .error / .always only (NO .finally).
function wrapAngular115Promise(nativePromise) {
  const q = {
    then(onFulfilled, onRejected) {
      return wrapAngular115Promise(nativePromise.then(onFulfilled, onRejected));
    },
    always(cb) {
      return wrapAngular115Promise(nativePromise.then(
        val => { cb(); return val; },
        err => { cb(); throw err; }
      ));
    }
  };
  return q;
}
function request(method, url, data) {
  let resolve, reject;
  const nativePromise = new Promise((res, rej) => { resolve = res; reject = rej; });
  const promise = wrapAngular115Promise(nativePromise);
  const row = {
    method, url, data,
    resolve: body => { if (row.success) row.success(body); resolve({data:body}); },
    reject: body => { if (row.error) row.error(body); reject({data:body}); }
  };
  promise.success = fn => { row.success = fn; return promise; };
  promise.error = fn => { row.error = fn; return promise; };
  requests.push(row); return promise;
}
const angular = {forEach: (items, fn) => Object.keys(items).forEach(k => fn(items[k], k)), identity: v => v};
vm.runInNewContext('moduleStub' + source.slice(start, end), {
  moduleStub, angular, window, GetDateTime: () => 'fixture', FormData: class { append() {} },
  document:{getElementById:()=>({click(){}})}, Alertify:{log:{create:(type,text)=>messages.push({type,text})}}
});
factory(scope, {get:(url, options)=>request('GET',url,options), post:(url, data)=>request('POST',url,data)}, fn => timers.push(fn));
const settle = async () => { for (let i=0;i<8;i++) await Promise.resolve(); };
(async () => {
  timers.shift()();
  requests.shift().resolve({ok:true,csrf:'token',data:[{dir:'fixture',items:['etc/scripta.conf']}]});
  assert.equal(scope.backupCsrf,'token');
  scope.backupExport();
  assert(scope.backupBusy);
  assert.equal(scope.backupLocal(),null,'ignore duplicate clicks');
  let req = requests.shift();
  assert.equal(req.method,'POST');
  assert.equal(new URLSearchParams(req.data).get('backup'),'[]','helper captures the entire allowlisted application dataset');
  assert.equal(new URLSearchParams(req.data).get('csrf'),'token');
  req.resolve({ok:false,error:'disk full'}); await settle();
  assert.equal(window.location.href,'','failed snapshot cannot download a stale backup');
  assert.equal(scope.backupBusy,false);
  scope.backupName='first'; scope.backupExport(); scope.backupName='second';
  requests.shift().resolve({ok:true}); await settle();
  assert.equal(window.location.href,'f_backup.php?export=first','export uses the name actually backed up');
  timers.shift()(); requests.shift().resolve({ok:true,data:[{dir:'fixture',items:['etc/scripta.conf']}]});
  confirmation = null;
  scope.restore();
  assert.equal(confirmation,null,'restore uses inline flip confirmation instead of modal overlay');
  assert.equal(scope.bsBackupRestoreConfirm,true,'clicking Restore flips confirmation bar');
  assert.equal(scope.bsBackupRestoreTarget,'fixture');
  assert.equal(requests.length,0,'restore requires explicit confirmation');
  scope.bsCancelBackupConfirm();
  assert.equal(scope.bsBackupRestoreConfirm,false,'Cancel closes inline restore confirmation');
  scope.restore();
  scope.bsConfirmRestoreBackup();
  assert.equal(scope.bsBackupRestoreConfirm,false);
  requests.shift().resolve({ok:false,error:'bad archive'}); await settle();
  assert.equal(timers.length,0,'failed restore cannot schedule a restart');
  assert.equal(syncs.length,0);
  scope.restore(); scope.bsConfirmRestoreBackup(); requests.shift().resolve({ok:true,network_staged:true}); await settle();
  assert.equal(syncs.length,3); assert.equal(timers.length,1);
  timers.shift()(); req=requests.shift(); assert.equal(req.method,'POST');
  assert.equal(req.url,'f_blakestream.php?action=restart'); assert.deepEqual(req.data,{});
  const msgCountBefore = messages.length;
  req.resolve({ok:true,restarted:true}); await settle();
  assert.equal(messages[msgCountBefore].type,'info');
  assert.equal(messages[msgCountBefore].text,'Miner: restart triggered');
  scope.restore(); scope.bsConfirmRestoreBackup(); requests.shift().resolve({ok:true}); await settle();
  timers.shift()(); req=requests.shift();
  assert.equal(req.url,'f_blakestream.php?action=restart');
  req.resolve({ok:true,restarted:false,restart_pending:true,message:'restart queued'}); await settle();
  assert.equal(messages[messages.length-1].type,'warning');
  assert.equal(messages[messages.length-1].text,'restart queued');
  scope.backupImport({size:17*1024*1024}); assert.equal(requests.length,0,'reject oversized archives before upload');
  scope.backupImport({size:10});
  const importReq = requests.shift();
  assert.equal(importReq.method,'POST');
  importReq.resolve({ok:true,data:[]}); await settle();
  timers.shift()(); requests.shift().resolve({ok:true,csrf:'token',data:[{dir:'alpha',items:['etc/scripta.conf']},{dir:'beta',items:['etc/scripta.conf']}]});
  confirmation = null;
  scope.bsDeleteBackup();
  assert.equal(confirmation,null,'delete uses inline flip confirmation instead of modal overlay');
  assert.equal(scope.bsBackupDeleteConfirm,true,'clicking Delete flips confirmation bar');
  assert.equal(scope.bsBackupDeleteTarget,'alpha','flip captures the selected backup name');
  assert.equal(requests.length,0,'clicking Delete does not delete before confirming');
  scope.choose(1);
  assert.equal(scope.bsBackupDeleteConfirm,false,'selecting another backup cancels pending delete confirmation');
  assert.equal(scope.bsBackupDeleteTarget,'');
  scope.bsDeleteBackup();
  assert.equal(scope.bsBackupDeleteConfirm,true);
  assert.equal(scope.bsBackupDeleteTarget,'beta');
  scope.bsCancelDeleteBackup();
  assert.equal(scope.bsBackupDeleteConfirm,false,'Cancel closes inline delete confirmation');
  assert.equal(scope.bsBackupConfirmMode,'delete','confirm mode stays intact while closing flip rotates back');
  assert.equal(scope.bsBackupConfirmLabel,'beta','confirm label stays intact while closing flip rotates back');
  assert.equal(requests.length,0);
  scope.bsDeleteBackup();
  scope.bsConfirmDeleteBackup();
  assert.equal(scope.bsBackupDeleteConfirm,false);
  req = requests.shift();
  assert.equal(req.method,'POST');
  assert.equal(new URLSearchParams(req.data).get('delete'),'beta');
  assert.equal(new URLSearchParams(req.data).get('csrf'),'token');
  req.resolve({ok:true}); await settle();
  assert.equal(scope.backupBusy,false,'backupBusy resets cleanly after delete under AngularJS 1.1.5 $q');
  timers.shift()(); requests.shift().resolve({ok:true,csrf:'token',data:[{dir:'alpha',items:['etc/scripta.conf']}]});
  scope.renameInput='alpha2';
  scope.bsRenameBackup();
  assert.equal(scope.backupBusy,true);
  requests.shift().reject({ok:false,error:'rename rejected'}); await settle();
  assert.equal(scope.backupBusy,false,'backupBusy resets cleanly after HTTP error rejection under AngularJS 1.1.5 $q');
  const template = fs.readFileSync(path.join(__dirname,'../overlay/var/www/partials/backup.html'),'utf8');
  assert(!template.includes('reload(500)') && !template.includes('<iframe'),'import completion is not guessed with a timer');
  assert(template.includes('bs-glass-page bs-backup-page'), 'Backup view uses shared frosted glass page container');
  assert(template.includes('<h3 class="sr-only">Backup</h3>'), 'Backup heading stays screen-reader accessible');
  assert(template.includes('bs-backup-restore-grid') && template.includes('bs-backup-file-chip'), 'Backup view renders archive grid and included-file chips');
  assert(template.includes('bs-inline-row-flip bs-backup-delete-flip') && template.includes('bsConfirmDeleteBackup()') && template.includes('bsConfirmRestoreBackup()') && template.includes('bs-btn-danger-glass'), 'Backup delete and restore use smooth inline row 3D flip confirmations');
  assert(template.includes('id="bsBackupFile"'), 'Backup view preserves hidden file input');
  const css = fs.readFileSync(path.join(__dirname,'../overlay/var/www/css/blakestream-dark.css'),'utf8');
  assert(css.includes('.bs-modal-box') && css.includes('backdrop-filter: blur(18px)'), 'confirm modal uses frosted glass surface');
  assert(css.includes('.alertify-log') && css.includes('bottom: 52px;'), 'toast overlays use frosted glass above sticky footer');
  console.log('PASS backup busy guard, complete dataset, failed export/restore, completed import handling and frosted glass layout');
})().catch(error => { console.error(error); process.exit(1); });
