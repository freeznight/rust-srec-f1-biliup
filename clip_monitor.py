"""Read-only projection of independent clip workflows into Srec Studio."""
import json,re,math
from pathlib import Path
BV=re.compile(r'BV[A-Za-z0-9]{10}\Z')
BATCH=re.compile(r'(?:clip|publish)_\d{8}(?:_[A-Za-z0-9-]+)?\Z')
def read_json(p,default):
    try:
        if not p.is_file() or p.stat().st_size>5_000_000:return default
        x=json.loads(p.read_text('utf-8-sig'));return x if isinstance(x,type(default)) else default
    except (OSError,ValueError,UnicodeError):return default

def keyed(rows):
    return {r['id']:r for r in rows if isinstance(r,dict) and isinstance(r.get('id'),str) and re.fullmatch(r'clip\d+',r['id'])}
def duration(x):
    try:
        n=float(x);return n if math.isfinite(n) and n>=0 else None
    except (ValueError,TypeError):return None

def load_clip_monitor(root=None):
    result={'clips':[],'clip_batches':[],'clip_storage':'offline'}
    try:
        if root is None:return result
        root=Path(root).resolve()
        if not root.is_dir():return result
        folders=sorted((p for p in root.iterdir() if BATCH.fullmatch(p.name) and p.is_dir() and p.resolve().is_relative_to(root)),key=lambda p:p.name,reverse=True)
    except OSError:return result
    result['clip_storage']='online'
    for folder in folders:
        legacy=folder.name.startswith('publish_')
        drafts=keyed(read_json(folder/('submitted_metadata.json' if legacy else '投稿资料.json'),[]))
        candidates=keyed(read_json(folder/'candidates.json',[]))
        renders=keyed(read_json(folder/'short_subtitles'/'render_results.json',[]))
        clips=keyed(read_json(folder/'clip_results.json',[]))
        approved=keyed(read_json(folder/'bili_approved_manifest.json',[]))
        public=keyed(read_json(folder/'bili_public_verification.json',[]))
        ledger=read_json(folder/('submission_ledger.json' if legacy else 'bili_submission_ledger.json'),{})
        ledger={k:v for k,v in ledger.items() if isinstance(k,str) and re.fullmatch(r'clip\d+',k) and isinstance(v,dict)}
        asr=read_json(folder/'state.json',{});source=read_json(folder/'source.json',{});batch_rows=[]
        batchdate=folder.name.split('_')[1];date=f'{batchdate[:4]}-{batchdate[4:6]}-{batchdate[6:8]}'
        source_title=source.get('title') or ''
        if legacy and drafts:
            desc=next(iter(drafts.values())).get('desc','');m=re.search(r'原直播：([^\n]+)',desc) if isinstance(desc,str) else None
            if m:source_title=m.group(1)
        for cid in sorted(set(candidates)|set(clips)|set(renders)|set(drafts)|set(approved)|set(ledger),key=lambda s:int(s[4:])):
            draft=drafts.get(cid,{});a=approved.get(cid,{});l=ledger.get(cid,{});v=public.get(cid,{});r=clips.get(cid,{});c=candidates.get(cid,{});rr=renders.get(cid,{})
            title=next((x.get('title') for x in (l,a,draft,rr,r,c) if isinstance(x.get('title'),str) and x['title']),cid)
            dur=next((n for n in (duration(x) for x in (draft.get('duration'),draft.get('seconds'),rr.get('duration'),r.get('duration'),l.get('duration'))) if n is not None),None)
            bv=l.get('bv');bv=bv if isinstance(bv,str) and BV.fullmatch(bv) else None
            if not bv:
                raw=l.get('receipt_bvs');bv=raw[0] if isinstance(raw,list) and len(raw)==1 and isinstance(raw[0],str) and BV.fullmatch(raw[0]) else None
            status=l.get('status');state='approved' if a else 'draft' if draft or rr else 'preparing';detail=''
            if status=='sending':state='sending'
            elif status in ('needs_review','submitted_unverified'):state='needs_review'
            elif status=='verified_submitted':
                state='transcoding' if l.get('state')==-60 else 'reviewing' if l.get('state') in (-1,-30) else 'submitted';detail=str(l.get('state_desc') or '')
            if status=='verified_submitted' and bv and (l.get('public_playable') is True and l.get('public_code')==0 or v.get('status')=='public_verified' and v.get('bv')==bv and v.get('title')==title and v.get('state')==0 and v.get('anonymous_view_code')==0 and v.get('play_code')==0 and v.get('cdn_status') in (200,206) and v.get('sample_bytes',0)>0):
                state='public';detail='公开播放已核验'
            resource=next((x for x in (a.get('video'),draft.get('video'),rr.get('output'),r.get('output')) if isinstance(x,str) and Path(x).exists()),str(folder))
            row=dict(id=folder.name+'/'+cid,batch=folder.name,source=source_title or date,date=date,title=title,duration=dur,state=state,bv=bv,detail=detail,resource=resource,checked_at=v.get('checked_at') or l.get('last_checked'))
            batch_rows.append(row)
        if not batch_rows and not asr:continue
        batch=dict(id=folder.name,source=source_title or date,date=date,phase=asr.get('phase') or ('legacy' if legacy else 'preparing'),completed_segments=asr.get('completed_segments'),total_segments=asr.get('total_segments'),count=len(batch_rows),public=sum(x['state']=='public' for x in batch_rows))
        result['clip_batches'].append(batch);result['clips'].extend(batch_rows)
    result['clip_batches'].sort(key=lambda b:(b['date'],b['id'].startswith('clip_')),reverse=True)
    order={b['id']:i for i,b in enumerate(result['clip_batches'])};result['clips'].sort(key=lambda r:(order[r['batch']],int(r['id'].rsplit('clip',1)[1])))
    return result
