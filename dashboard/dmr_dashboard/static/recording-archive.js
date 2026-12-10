(()=>{
'use strict';
window.DMRArchive={
 describe(value={}){
  const t=text=>window.DMRi18n?.t(text)||text,worker=value.archive_worker;
  let state='归档状态待确认';
  if(worker?.warning)state=worker.warning;
  else if(worker?.foreign_worker===true)state='正在等待先前归档进程';
  else if(worker?.busy===true)state='正在归档';
  else if(worker?.busy!==false||worker?.foreign_worker!==false||!Number.isInteger(value.pending_archive)||value.pending_archive<0)state='归档状态待确认';
  else if(value.nfs_enabled===false)state=value.pending_archive>0?'归档已暂停，待传录音保留':'NFS 归档已关闭';
  else if(value.nfs_enabled===true)state=value.pending_archive>0?'等待归档':'归档队列空闲';
  const pending=Number.isInteger(value.pending_archive)&&value.pending_archive>=0?String(value.pending_archive):'—';
  return t(state)+' · '+t('待传：')+pending;
 }
};
})();
