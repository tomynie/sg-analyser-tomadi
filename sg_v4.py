"""SG Analyser Tomadi V6. Local, reproducible preview and batch. Only trust your own Cellpose NPY."""
from pathlib import Path
from dataclasses import dataclass, asdict
import csv, json, re, math, datetime, argparse, threading, queue, traceback, os
from collections import defaultdict
import numpy as np
import tifffile as tif
from scipy import ndimage as ndi
from skimage.segmentation import watershed, find_boundaries
from PIL import Image, ImageDraw
import sg_analyzer as old
import sg_naming
import sg_conditions
import sg_outputs
import sg_safeload
import sg_manifest
import sg_corrections
import sg_report
import sg_workbook
import sg_results_v5
import sg_halfmax
import sg_detection as det
from functools import lru_cache
import hashlib
import uuid
import sg_progressive
import sg_prism
import sg_experiments as exp

@dataclass(frozen=True)
class Pair:
    key: str
    signal: Path
    mask: Path
    source: str

@dataclass(frozen=True)
class Settings:
    prominence: int=3
    threshold: int=45
    min_pixels: int=1
    count_min: int=0
    channel: int=2
    exclude_edge: bool=False
    split: bool=False
    pixel_um: float|None=None
    engine: str='Local multiscale'
    fiji_dir: str=''
    strict: bool=False
    exclude_edge_maxima: bool=False
    bg_radius: int=8
    sigma_min: float=0.7
    sigma_max: float=2.0
    local_min: int=0
    corrected_area: bool=False
    max_pixels: int=0
    min_circularity: float=0.0
    reject_shape_count: bool=False
    split_method: str="Watershed"
    half_max: bool=False           # EXPERIMENTAL extra output (sg_halfmax.py); changes no other measure

def signature(s):
    z=asdict(s);z.pop('split');z.pop('split_method',None);z.pop('half_max',None);return hashlib.sha256(json.dumps(z,sort_keys=True).encode()).hexdigest()

def edit_peaks(peaks,edits,m):
    pts=set(map(tuple,peaks.tolist()))
    for y,x in edits.get('remove',[]):pts.discard((y,x))
    for y,x in edits.get('add',[]):
        if 0<=y<m.shape[0] and 0<=x<m.shape[1] and m[y,x]>0:pts.add((y,x))
    return np.array(sorted(pts),dtype=int).reshape(-1,2)


# Normalize case/space only; preserve field identifiers and duplicate suffixes.
def norm(s): return re.sub(r'[\s_-]+','_',s.strip().casefold()).strip('_')
def classify(stem):
    n=norm(stem)
    if re.search(r'\(\d+\)$',n) or any(t in n for t in ('_cp_masks','_qc','segmented','_maxima','_signal','_threshold','_watershed')):return n,'ignore'
    for suffix,kind in [('_original_zstack','ignore'),('_original_z_stack','ignore'),('_zstack','ignore'),('_dapi_max','ignore'),('_g3bp1_max','g3bp1'),('_merged_max','merged'),('_merge_max','merged')]:
        match=re.search(re.escape(suffix)+r'(?=_|$)',n)
        if match:return (n[:match.start()]+n[match.end():]).strip('_'),kind
    if re.search(r'\(\d+\)$',n) or any(t in n for t in ('zstack','z_stack','_cp_masks','_qc','segmented','_maxima','_signal','_dapi','_original','_threshold','_watershed')): return n,'ignore'
    return n,'generic'

def scan(folder,only=None):
    """only (V10, several folders at once): sub-folders of folder to read; the others are not looked at."""
    folder=Path(folder); out=[]; log=[]; ignored=[]; groups=defaultdict(lambda:defaultdict(list))
    if only:folder=folder.resolve();only=[Path(o).resolve() for o in only]   # same spelling as folder for relative paths
    files=sorted({p for r in (only or [folder]) for p in Path(r).rglob('*')})
    for p in files:
        if not p.is_file(): continue
        rel=p.relative_to(folder)
        if any(x.startswith(('SG_V6_','SG_V5_','SG_V4_','SG_V3_','SG_V2_','Fiji_Audit_')) or x in ('Control_images','Graphs','Fiji_work','Technical_data','Prism','Tomadi_mask_history') for x in rel.parts[:-1]):continue
        n=p.name.casefold(); kind=None
        if n.endswith('_seg.npy'): base=p.name[:-8];kind='npy'
        elif re.search(r'_cp_masks\.(png|tiff?)$',n):base=re.sub(r'_cp_masks$','',p.stem,flags=re.I);kind='mask'
        elif p.suffix.lower() in ('.tif','.tiff'):
            base=p.stem; key,kind=classify(base)
            if kind=='ignore':ignored.append(str(rel));continue
        else:continue
        key,source=classify(base)
        if source=='ignore':ignored.append(str(rel));continue
        groups[(str(rel.parent),key)][kind].append(p)
    for (parent,key),g in sorted(groups.items()):
        name=(Path(parent)/key).as_posix()
        masks=g['npy'] or g['mask']
        ims=g['g3bp1'] or g['merged'] or g['generic']
        if not masks or not ims:
            log.append(f'IGNORE | {name} | '+('missing mask' if not masks else 'missing MAX image'));continue
        if len(masks)!=1 or len(ims)!=1:
            log.append(f'AMBIGUOUS | {name} | images: {[x.name for x in ims]} ; masks: {[x.name for x in masks]}');continue
        p,m=ims[0],masks[0];source=classify(p.stem)[1]
        if len(g['mask']) and g['npy']:log.append(f'INFO | {name} | NPY mask preferred; PNG/TIF export ignored')
        out.append(Pair(name,p,m,source));log.append(f'OK | {name} | {p.name} + {m.name}')
    log.extend('IGNORE | '+x+' | unused file' for x in ignored)
    return out,log

def load(p,s):
    with tif.TiffFile(p.signal) as f:
        a=f.series[0].asarray(); axes=f.series[0].axes
        if axes=='YX':pass
        elif axes=='CYX' and p.source!='g3bp1':
            if not 1<=s.channel<=a.shape[0]:raise ValueError(f'Channel {s.channel} absent ({a.shape[0]} channels)')
            a=a[s.channel-1]
        else:raise ValueError(f'Unsupported format {axes} {a.shape}: provide a 2D YX or CYX MAX, not a Z-stack or RGB merge.')
        if a.dtype!=np.uint8:raise ValueError('Not 8-bit: automatic intensity conversion disabled.')
        if s.pixel_um is not None:sx=sy=s.pixel_um
        else:
            unit=str((f.imagej_metadata or {}).get('unit','')).lower()
            if unit in ('micron','um','µm','μm','micrometer','micrometre','microns'):
                xr=f.pages[0].tags['XResolution'].value;yr=f.pages[0].tags['YResolution'].value;sx=xr[1]/xr[0];sy=yr[1]/yr[0]
            else:raise ValueError('Missing TIFF calibration: enter verified µm/pixel.')
    if p.mask.suffix.lower()=='.npy':m=sg_safeload.load_cellpose_masks(p.mask)  # no code execution from pickles
    elif p.mask.suffix.lower()=='.png':m=np.asarray(Image.open(p.mask))
    else:m=tif.imread(p.mask)
    if m.shape!=a.shape or m.dtype.kind not in 'ui' or np.any(m<0) or not np.any(m):raise ValueError('Invalid or empty mask, or mismatched dimensions.')
    if m.max()>2147483647:raise ValueError('Cell IDs out of range.')
    m=m.astype(np.int32)
    if p.mask.suffix.lower()!='.npy' and len(np.unique(m[m>0]))==1 and ndi.label(m>0,old.STRUCT)[1]>1:raise ValueError('Binary mask without cell IDs: use _seg.npy.')
    if not all(math.isfinite(x) and x>0 for x in (sx,sy)):raise ValueError('Invalid calibration')
    return a,m,float(sx),float(sy)

HALF_MAX='Half-max (EXPERIMENTAL)'   # separation/size method, docs/HALF_MAX_DEFINITION.md; results[3]
PROG2='Progressive split V2'   # V10.3 separation/size method, docs/PROGRESSIVE_V2.md; results[3] (computed only when selected)

def _halfmax_result(a,m,s,name,peaks,accepted,area_signal,sx,sy,shape_ok):
    """Size of every counted granule by half-max (floor='clip'), same counted granules and cells as the
    other modes; minimum area and shape filters applied to the half-max region as to the other modes."""
    import sg_area_methods as am
    keep=[k for k,(y,x) in enumerate(peaks) if int(m[y,x]) in accepted]
    pk=np.asarray([peaks[k] for k in keep],int).reshape(-1,2)
    regions=np.zeros(a.shape,np.int32)
    res=am.half_max(area_signal,m,s.threshold,pk,floor='clip',regions=regions) if len(pk) else {}
    sl=ndi.find_objects(regions);by={i:[] for i in sorted(accepted)};gs=[];ok={}
    for i,k in enumerate(keep):
        y,x=peaks[k];cell=int(m[y,x]);px,status=res[i];area=None
        if px is not None:
            box=sl[i] if i<len(sl) else None;region=(regions[box]==i+1) if box is not None else None
            if px<s.min_pixels:status='Below minimum area'
            elif region is not None and not shape_ok(None,region):status='Fails shape filter'
            else:
                area=float(px*sx*sy);ok[i+1]=status==sg_halfmax.FULL
        g=[name,cell,int(x),int(y),int(a[y,x]),area,status];gs.append(g);by[cell].append(g)
    full=np.isin(regions,[k for k,f in ok.items() if f])&(regions>0);limited=np.isin(regions,[k for k,f in ok.items() if not f])&(regions>0)
    rows=[]
    for cell,gg in by.items():
        ar=[g[5] for g in gg if g[5] is not None];n=len(gg);k=len(ar)
        rows.append([name,cell,n,int(n>0),int(k>0),k,n-k,float(np.mean(ar)) if k else None])
    info=dict(cells=len(rows),detected=len(peaks),ignored_peaks=len(peaks)-len(keep),edge_cells=len(set(np.r_[m[0],m[-1],m[:,0],m[:,-1]])-{0}),pixel_x_um=sx,pixel_y_um=sy,signal_min=int(a.min()),signal_max=int(a.max()),count=sum(r[2] for r in rows),measured=sum(r[5] for r in rows),estimated=sum(g[6]==sg_halfmax.FULL and g[5] is not None for g in gs),unmeasured=sum(r[6] for r in rows),clusters=0)
    return (rows,gs,full,limited,info),regions

def _prog2_result(a,m,s,name,peaks,accepted,area_signal,sx,sy,shape_ok,comp,bycomp,valid,slices,lo,hi,edgecomps):
    """V10.3 Progressive split V2 (sg_progressive.own_level_component): threshold ladder per sub-group for the
    separation, each granule's own threshold (half way between its peak and its cell's diffuse level, never below
    the area threshold) for the size. Same counted granules and cells as the other modes."""
    base=sg_progressive.cell_levels(area_signal,m,s.threshold);regions=np.zeros(a.shape,np.int32);own={}
    for j in sorted(valid):
        ids=bycomp[j];sl=slices[j-1];region=comp[sl]==j
        coords=[(int(peaks[k-1,0])-sl[0].start,int(peaks[k-1,1])-sl[1].start) for k in ids]
        labels,status=sg_progressive.own_level_component(area_signal[sl],region,coords,s.threshold,base.get(int(lo[j]),0.))
        dst=regions[sl]
        for i,k in enumerate(ids,1):dst[labels==i]=k;own[k]=status[i-1]
    sl=ndi.find_objects(regions);by={i:[] for i in sorted(accepted)};gs=[];meas_ids=[];est_ids=[];ignored=0
    for k,(y,x) in enumerate(peaks,1):
        cell=int(m[y,x]);j=int(comp[y,x]);area=None
        if cell not in accepted:ignored+=1;continue
        if j==0:status='Below size threshold'
        elif lo[j]!=cell or hi[j]!=cell:status='Component crosses cell boundary'
        elif j in edgecomps:status='Component touches image edge'
        else:
            status=own[k];box=sl[k-1] if k-1<len(sl) else None;px=int(np.count_nonzero(regions[box]==k)) if box is not None else 0
            if px<s.min_pixels:status='Split below minimum area' if len(bycomp[j])>1 else 'Below minimum area'
            elif not shape_ok(j if len(bycomp[j])==1 else None,regions[box]==k):status='Split fails shape filter' if len(bycomp[j])>1 else 'Fails shape filter'
            else:area=float(px*sx*sy);(meas_ids if status=='Measured' else est_ids).append(k)
        g=[name,cell,int(x),int(y),int(a[y,x]),area,status];gs.append(g);by[cell].append(g)
    measured=np.isin(regions,meas_ids)&(regions>0);estimated=np.isin(regions,est_ids)&(regions>0)
    rows=[]
    for cell,gg in by.items():
        ar=[g[5] for g in gg if g[5] is not None];n=len(gg);k=len(ar)
        rows.append([name,cell,n,int(n>0),int(k>0),k,n-k,float(np.mean(ar)) if k else None])
    info=dict(cells=len(rows),detected=len(peaks),ignored_peaks=ignored,edge_cells=len(set(np.r_[m[0],m[-1],m[:,0],m[:,-1]])-{0}),pixel_x_um=sx,pixel_y_um=sy,signal_min=int(a.min()),signal_max=int(a.max()),count=sum(r[2] for r in rows),measured=sum(r[5] for r in rows),estimated=len(est_ids),unmeasured=sum(r[6] for r in rows),clusters=sum(len(bycomp[j])>1 for j in valid))
    return (rows,gs,measured,estimated,info),regions

def compute(a,m,sx,sy,s,name,edits=None,resolve=None):
    """resolve(fingerprint, n_auto) -> (edits, status) picks the manual corrections valid for
    this exact automatic detection (sg_corrections); edits= applies corrections unconditionally."""
    if not (1<=s.prominence<=255 and 1<=s.threshold<=255 and 0<=s.count_min<=255 and s.min_pixels>=1):raise ValueError('Settings out of range')
    if not (0<=s.bg_radius<=40 and 0.3<=s.sigma_min<=s.sigma_max<=6 and 0<=s.min_circularity<=1 and s.max_pixels>=0):raise ValueError('Invalid local detection or shape settings')
    corrected,response=det.signals(a,s)
    peaks,raw_peaks=det.detect(a,s,corrected,response,return_raw=True)
    intensity_peaks=peaks.copy()
    area_signal=corrected if s.corrected_area else a
    fg=area_signal>=s.threshold
    comp,n=ndi.label(fg,old.STRUCT)
    areas=np.bincount(comp.ravel(),minlength=n+1)
    slices=ndi.find_objects(comp)
    def shape_ok(j,region=None):
        area=areas[j] if region is None else int(region.sum())
        if s.max_pixels and area>s.max_pixels:return False
        if s.min_circularity:
            region=(comp[slices[j-1]]==j) if region is None else region
            if det.circularity(region)<s.min_circularity:return False
        return True
    if s.reject_shape_count and len(peaks):
        cc=comp[tuple(peaks.T)]; counts=np.bincount(cc,minlength=n+1)
        peaks=np.asarray([pt for pt,j in zip(peaks,cc) if j==0 or counts[j]>1 or shape_ok(j)],dtype=int).reshape(-1,2)
    auto_peaks=peaks.copy();auto_fp=sg_corrections.fingerprint(auto_peaks,a.shape)
    if resolve is not None:edits,corrections_status=resolve(auto_fp,len(auto_peaks))
    else:corrections_status=sg_corrections.applied_label(edits) if edits and (edits.get('add') or edits.get('remove')) else 'None'
    if edits:peaks=edit_peaks(peaks,edits,m)
    lo=np.full(n+1,np.iinfo(np.int32).max,np.int32);hi=np.zeros(n+1,np.int32)
    np.minimum.at(lo,comp.ravel(),m.ravel());np.maximum.at(hi,comp.ravel(),m.ravel())
    edgecomps=set(np.r_[comp[0],comp[-1],comp[:,0],comp[:,-1]])
    edgecells=set(np.r_[m[0],m[-1],m[:,0],m[:,-1]])-{0}
    cells=set(map(int,np.unique(m)))-{0}; accepted=cells-(edgecells if s.exclude_edge else set())
    # Audit disjoint exclusions in processing order; raw Fiji points never changed.
    raw_set=set(map(tuple,raw_peaks.tolist())); intensity_set=set(map(tuple,intensity_peaks.tolist())); auto_set=set(map(tuple,auto_peaks.tolist())); final_set=set(map(tuple,peaks.tolist()))
    audit_rows=[];audit_counts=defaultdict(int)
    for y,x in sorted(raw_set|final_set):
        pt=(y,x);cell=int(m[y,x]);source='Engine' if pt in raw_set else 'Manual addition'
        if pt in raw_set and pt in final_set and pt not in auto_set:
            # Raw peak removed by a filter, then added back by hand: audit both events
            # so that raw - exclusions + additions = final still balances (E6).
            reason='Intensity or local contrast filter' if pt not in intensity_set else 'Shape count filter'
            audit_counts[reason]+=1;audit_rows.append([name,int(x),int(y),cell,int(a[y,x]),'Engine',reason])
            source='Manual addition'
        if source=='Manual addition':reason='Manual addition counted' if cell in accepted else 'Manual addition excluded'
        elif pt in final_set:
            if cell==0:reason='Outside Cellpose cells'
            elif cell not in accepted:reason='Excluded border cell'
            else:reason='Counted engine maximum'
        elif pt not in intensity_set:reason='Intensity or local contrast filter'
        elif pt not in auto_set:reason='Shape count filter'
        else:reason='Manual removal'
        audit_counts[reason]+=1;audit_rows.append([name,int(x),int(y),cell,int(a[y,x]),source,reason])
    bycomp=defaultdict(list)
    for k,(y,x) in enumerate(peaks,1):bycomp[int(comp[y,x])].append(k)
    valid={j for j in bycomp if j>0 and lo[j]==hi[j] and lo[j] in accepted and j not in edgecomps}
    marker=np.zeros(a.shape,np.int32)
    for k,(y,x) in enumerate(peaks,1):
        if int(comp[y,x]) in valid:marker[y,x]=k
    # Marker-controlled watershed on negative fluorescence, constrained to valid threshold components.
    # No watershed-line deletion: split estimates partition the entire threshold area.
    ws=watershed(-area_signal.astype(np.float32),marker,mask=np.isin(comp,list(valid)),connectivity=old.STRUCT) if valid else np.zeros_like(comp)
    splitareas=np.bincount(ws.ravel(),minlength=len(peaks)+1)
    # Progressive threshold: determine actual intensity-separated cores before
    # estimating individual base-threshold areas. No forced split if unresolved.
    progressive=np.zeros_like(comp);progressive_detail={};cluster_details=[]
    for j in sorted(valid):
        ids=bycomp[j]
        if len(ids)<2:continue
        sl=slices[j-1];region=comp[sl]==j;signal=area_signal[sl]
        coords=[(int(peaks[k-1,0])-sl[0].start,int(peaks[k-1,1])-sl[1].start) for k in ids]
        labels,level,sizes,reason=sg_progressive.split_component(signal,region,coords,s.threshold)
        if labels is None:
            for k in ids:
                y,x=peaks[k-1];cluster_details.append([name,j,int(m[y,x]),int(x),int(y),len(ids),None,None,None,reason])
            continue
        dst=progressive[sl];lookup=np.array([0]+ids,dtype=np.int32);dst[region]=lookup[labels[region]]
        for i,k in enumerate(ids,1):
            y,x=peaks[k-1];grown=int(np.count_nonzero(labels==i));progressive_detail[k]=(level,sizes[i-1],grown)
            cluster_details.append([name,j,int(m[y,x]),int(x),int(y),len(ids),level,float(sizes[i-1]*sx*sy),float(grown*sx*sy),reason])
    progareas=np.bincount(progressive.ravel(),minlength=len(peaks)+1)
    results=[]
    for split_mode in (0,1,2):
        split=split_mode>0; split_labels=progressive if split_mode==2 else ws; selected_areas=progareas if split_mode==2 else splitareas
        gs=[];by={i:[] for i in sorted(accepted)};measured=np.zeros(a.shape,bool);estimated=np.zeros_like(measured)
        keepcomps=[];keepws=[];ignored=0
        for k,(y,x) in enumerate(peaks,1):
            cell=int(m[y,x]);j=int(comp[y,x]);area=None
            if cell not in accepted:ignored+=1;continue
            if j==0:status='Below size threshold'
            elif lo[j]!=cell or hi[j]!=cell:status='Component crosses cell boundary'
            elif j in edgecomps:status='Component touches image edge'
            elif len(bycomp[j])>1:
                if not split:status='Multiple maxima in component'
                elif split_mode==2 and k not in progressive_detail:status='Progressive separation unresolved'
                elif selected_areas[k]<s.min_pixels:status='Split below minimum area'
                elif not shape_ok(j,split_labels[slices[j-1]]==k):status='Split fails shape filter'
                else:status='Estimated progressive area' if split_mode==2 else 'Estimated watershed area';area=float(selected_areas[k]*sx*sy);keepws.append(k)
            elif areas[j]<s.min_pixels:status='Below minimum area'
            elif not shape_ok(j):status='Fails shape filter'
            else:status='Measured';area=float(areas[j]*sx*sy);keepcomps.append(j)
            g=[name,cell,int(x),int(y),int(a[y,x]),area,status];gs.append(g);by[cell].append(g)
        measured=np.isin(comp,keepcomps)&(comp>0);estimated=np.isin(split_labels,keepws)&(split_labels>0)
        rows=[]
        for cell,gg in by.items():
            ar=[g[5] for g in gg if g[5] is not None];n=len(gg);k=len(ar)
            rows.append([name,cell,n,int(n>0),int(k>0),k,n-k,float(np.mean(ar)) if k else None])
        info=dict(cells=len(rows),detected=len(peaks),ignored_peaks=ignored,edge_cells=len(edgecells),pixel_x_um=sx,pixel_y_um=sy,signal_min=int(a.min()),signal_max=int(a.max()),count=sum(r[2] for r in rows),measured=sum(r[5] for r in rows),estimated=len(keepws),unmeasured=sum(r[6] for r in rows),clusters=sum(len(bycomp[j])>1 for j in valid))
        results.append((rows,gs,measured,estimated,info))
    halfmax=None
    if s.split_method==HALF_MAX:
        halfmax=_halfmax_result(a,m,s,name,peaks,accepted,area_signal,sx,sy,shape_ok);results.append(halfmax[0])
    elif s.split_method==PROG2:
        halfmax=_prog2_result(a,m,s,name,peaks,accepted,area_signal,sx,sy,shape_ok,comp,bycomp,valid,slices,lo,hi,edgecomps);results.append(halfmax[0])
    return dict(a=a,m=m,fg=fg,comp=comp,ws=ws,progressive=progressive,results=results,halfmax=halfmax and halfmax[1],extra_mode=s.split_method if halfmax else None,corrected=corrected,response=response,auto_peaks=auto_peaks,auto_fingerprint=auto_fp,corrections_status=corrections_status,applied_edits=edits or {},raw_peaks=raw_peaks,audit_rows=audit_rows,audit_counts=dict(audit_counts),cluster_details=cluster_details,manual_added={tuple(p) for p in (edits or {}).get("add",[])})

def marker(draw,x,y,color):
    """V10 detection marker on the 2x display: a small reticle (ring + four outer ticks) replacing the cross.
    Nothing is drawn on the detected pixel itself (the 2x2 block at x,y) nor next to it, so the maximum stays visible."""
    cx,cy=x+.5,y+.5
    draw.ellipse((cx-4,cy-4,cx+4,cy+4),outline=color,width=1)
    for dx,dy in ((1,0),(-1,0),(0,1),(0,-1)):
        draw.line((cx+dx*4,cy+dy*4,cx+dx*6,cy+dy*6),fill=color)

def cursor_spec(src):
    """Tk cursor value for a .cur file on Windows, or None. Tk refuses '@path' when the path has spaces,
    accents or backslashes (the case of this project folder), so the file is copied to a plain local folder."""
    if os.name!='nt' or not Path(src).is_file():return None
    plain=lambda p:p.isascii() and ' ' not in p
    p=Path(src).resolve().as_posix()
    if not plain(p):
        import shutil,tempfile
        d=Path(os.environ.get('LOCALAPPDATA') or tempfile.gettempdir())/'SG_Tomadi'/'cursors';dst=d/Path(src).name
        try:
            d.mkdir(parents=True,exist_ok=True)
            if not dst.is_file() or dst.read_bytes()!=Path(src).read_bytes():shutil.copyfile(src,dst)
        except OSError:return None
        p=dst.as_posix()
        if not plain(p):return None
    return '@'+p

def render(d,mode,contours=True,points=True,bright=1.,labels=False):
    a=d['a'];m=d['m']; signal=d['corrected'] if mode=='Background corrected' else d['response']*4 if mode=='Spot response (4x)' else a;g=np.clip(signal.astype(float)*bright,0,255).astype(np.uint8); rgb=np.repeat(g[...,None],3,axis=2)
    if mode in (HALF_MAX,PROG2) and (len(d['results'])<4 or d.get('extra_mode')!=mode):mode='Threshold'   # computed only when it is the selected method
    split=mode in ('Watershed','Progressive split');res=d['results'][3 if mode in (HALF_MAX,PROG2) else 2 if mode=='Progressive split' else int(split)]
    if mode=='Threshold':rgb[d['fg']]=[245,65,75]
    elif mode==PROG2:
        rows,gs,meas,est,info=res;rgb[meas]=[35,200,105];rgb[est]=[235,95,220]
        rgb[find_boundaries(d['halfmax'],connectivity=2,mode='inner')&(meas|est)]=[125,30,125]
    elif mode==HALF_MAX:
        rows,gs,full,limited,info=res;rgb[limited]=[35,200,105];rgb[full]=[235,95,220]   # green = threshold rule, magenta = estimated (as other modes)
        meas,est=full,limited;rgb[find_boundaries(d['halfmax'],connectivity=2,mode='inner')&(meas|est)]=[125,30,125]
    elif mode in ('Conservative','Watershed','Progressive split'):
        rows,gs,meas,est,info=res
        rgb[meas]=[35,200,105];rgb[est]=[235,95,220]
        if split:
            # Visible boundary between adjacent estimated subregions; area itself is not erased.
            b=find_boundaries(d['progressive'] if mode=='Progressive split' else d['ws'],connectivity=2,mode='inner')&est;rgb[b]=[125,30,125]
    if contours:rgb[find_boundaries(m,connectivity=1,mode='inner')&(m>0)]=[30,165,255]
    img=Image.fromarray(rgb).resize((a.shape[1]*2,a.shape[0]*2),Image.Resampling.NEAREST);draw=ImageDraw.Draw(img)
    if points and mode=='Raw maxima':
        for y,x in d['raw_peaks']:
            marker(draw,int(x)*2,int(y)*2,'#ffef50')
    if points and mode in ('Conservative','Watershed','Progressive split',HALF_MAX,PROG2,'Maxima'):
        for gg in res[1]:
            x,y=gg[2]*2,gg[3]*2;color='#ffb347' if gg[5] is None else '#f7a2ef' if gg[6].startswith('Estimated') else '#aaffaa'
            if mode=='Maxima':color='#ffef50'
            if (gg[3],gg[2]) in d.get('manual_added',set()):color='#66eaff'
            marker(draw,x,y,color)
    if labels:
        for r in res[0]:
            yy,xx=np.where(m==r[1]);k=np.argmin((yy-yy.mean())**2+(xx-xx.mean())**2);draw.text((int(xx[k])*2,int(yy[k])*2),str(r[1]),fill='white',stroke_width=1,stroke_fill='black')
    return img

def user_config_path():
    return Path.home()/'.sg_tomhadi_v4.json'

def condition_aliases():
    """Spellings the lab confirmed (Conditions table, V10), e.g. {"glu": "Glutamine"}: same for the interface and the CLI."""
    try:
        d=json.loads(user_config_path().read_text()).get('condition_aliases',{})
        return {str(k):str(v) for k,v in d.items()} if isinstance(d,dict) else {}
    except Exception:return {}

def default_meta(folder,p,custom=None):
    return sg_conditions.detect(p.signal.relative_to(folder),custom).condition,''

def _conditions_csv(folder,keys):
    out={};f=Path(folder)/'conditions.csv'
    if f.exists():
        with f.open(encoding='utf-8-sig',newline='') as h:
            sample=h.read(4096);h.seek(0)
            for r in csv.DictReader(h,dialect=csv.Sniffer().sniff(sample,delimiters=',;\t')):
                key=r['Image'].replace('\\','/').strip()
                if key in keys and r['Condition'].strip():out[key]=(r['Condition'].strip(),(r.get('Replicate') or '').strip())
    return out

def detect_conditions(folder,pp,custom=None):
    """Condition of every image and how it was found (sg_conditions). Lines of conditions.csv win (status 'csv')."""
    custom=condition_aliases() if custom is None else custom
    det={p.signal.relative_to(folder).as_posix():sg_conditions.detect(p.signal.relative_to(folder),custom) for p in pp}
    for key,(c,_) in _conditions_csv(folder,det).items():det[key]=sg_conditions.Detection(c,'csv','conditions.csv')
    return det

def get_meta(folder,pp,custom=None,detections=None):
    det=detections or detect_conditions(folder,pp,custom)
    meta={k:(d.condition,'') for k,d in det.items()}
    meta.update(_conditions_csv(folder,meta))
    return meta

def run_id(method='Not specified'):
    return sg_naming.run_id(method)

# ---- Checks shared by the interface and the command line (sg_cli.py): one implementation, same results. ----
QC_MODES=('Essential','All views')
METHODS=('Not specified','Heat Shock','Sodium arsenite (As)')
OTHER_METHOD='Other…'   # interface entry that asks for a lab-defined technique name (kept for next time)
def clean_method(m):
    """A standard technique, or a lab-defined name (1-40 printable characters). Raises ValueError."""
    if m==OTHER_METHOD:raise ValueError('Type a technique name.')
    return m if m in METHODS else sg_naming.clean_label(m)
def check_settings(x):
    if x.pixel_um is not None and (not math.isfinite(x.pixel_um) or x.pixel_um<=0):raise ValueError('Invalid calibration')
    if not (1<=x.prominence<=255 and 1<=x.threshold<=255 and 0<=x.count_min<=255 and x.min_pixels>=1 and x.channel>=1):raise ValueError('Settings out of range')
    return x

def method_from_folder(folder):
    """Stress induction suggested by the dataset folder name (what the interface preselects)."""
    n=Path(folder).name.casefold()
    return 'Heat Shock' if re.search(r'heat[ _-]*shock',n) else 'Sodium arsenite (As)' if 'arsenite' in n or re.search(r'(^|[ _-])as($|[ _-])',n) else 'Not specified'

def stress_hints(folder,pp):
    hints=set()
    for p in pp:
        name=str(p.signal.relative_to(folder)).casefold()
        if re.search(r'heat[ _-]*shock',name):hints.add('Heat Shock')
        if 'arsenite' in name or re.search(r'(^|[ /_-])as($|[ /_.-])',name):hints.add('Sodium arsenite (As)')
    return hints

def load_experiment(folder):
    experiment=dict(exp.DEFAULT);f=Path(folder)/'tomadi_experiment.json'
    if f.exists():experiment.update(json.loads(f.read_text(encoding='utf-8')))
    return experiment

def condition_counts(meta):
    counts=defaultdict(int)
    for c,r in meta.values():counts[sg_report.ALIASES.get(c.casefold(),c)]+=1
    return counts

def experiment_count(meta,experiment):
    return len({r or experiment.get('id','') for _,r in meta.values()}-{''})

def inactive_corrections(folder,pp,s,store,loader=None,identity=None):
    """'image: reason' for every image whose manual corrections will NOT be applied (checked on a copy)."""
    out=[];probe=store.copy()
    for p in pp:
        k=p.signal.relative_to(folder).as_posix()
        if not probe.has_any(k):continue
        try:
            a,m,sx,sy=(loader or load)(p,s);ids=identity(p) if identity else (sg_manifest.sha256(p.signal),sg_manifest.sha256(p.mask))
            st=compute(a,m,sx,sy,s,k,resolve=lambda fp,n:probe.resolve(k,*ids,fp,n,[signature(s)]))['corrections_status']
        except Exception as e:st=f'Check failed: {e}'
        if not st.startswith('Applied'):out.append(f'{k}: {st}')
    return out

def selected_result(s):
    return 0 if not s.split else 2 if s.split_method=='Progressive split' else 3 if s.split_method in (HALF_MAX,PROG2) else 1

INCOMPLETE='_INCOMPLETE'

def batch(folder,pp,out,s,meta,log,independent=False,edits=None,progress=lambda x:None,method="Not specified",runid=None,qc_mode='Essential',experiment=None,outputs=None):
    """Run the analysis into out+'_INCOMPLETE'; only a fully exported run, with its
    manifest.json, is renamed to out. A failed run keeps the suffix and an INCOMPLETE.txt."""
    folder,out=Path(folder),Path(out);runid=runid or run_id(method);work=out.with_name(out.name+INCOMPLETE)
    for d in (out,work):
        if d.exists():raise FileExistsError(f'Output folder already exists: {d}')
    try:
        outputs=sg_outputs.ALL if outputs is None else sg_outputs.clean(outputs)
        ret,ctx=_batch(folder,pp,work,s,meta,log,independent,edits,progress,method,runid,qc_mode,experiment,outputs)
        if outputs!=sg_outputs.ALL:progress('Removing unticked outputs…');sg_outputs.prune(work,outputs)   # V10, before the manifest
        progress('Writing manifest…')
        sg_manifest.write(work,runid=runid,version=ctx['settings']['Version'],settings=ctx['settings'],folder=folder,pairs=pp,used=ctx['used'],errors=ctx['errors'],edits=ctx['applied'],corrections=ctx['corrections'],counts={'images':len(pp),'analysed':len(ctx['used']),'failed':ret[2],'cells':ret[0],'granules':ret[1]})
    except BaseException as e:
        if work.exists():
            try:(work/'INCOMPLETE.txt').write_text(f'This run did NOT finish. Do not use these files.\nRun ID: {runid}\nError: {type(e).__name__}: {e}\n',encoding='utf-8')
            except OSError:pass
            e.add_note(f'Partial outputs kept in {work} (marked INCOMPLETE).')
        raise
    for attempt in range(20):  # OneDrive or an antivirus can hold a handle for a moment
        try:work.rename(out);break
        except PermissionError:
            if attempt==19:raise PermissionError(f'Run finished and verified, but {work} could not be renamed to {out.name} (a file is open?). Close it and rename the folder by hand.')
            import time;time.sleep(.5)
    return ret

def _batch(folder,pp,out,s,meta,log,independent,edits,progress,method,runid,qc_mode,experiment,outputs=None):
    outputs=sg_outputs.ALL if outputs is None else outputs;draw_qc='control_images' in outputs
    experiment={**exp.DEFAULT,**(experiment or {})}
    # Normalize condition labels, including known abbreviations; case variants are one group.
    canonical={}
    for key,(c,r) in meta.items():
        c=c.strip();c=sg_report.ALIASES.get(c.casefold(),c);canonical.setdefault(c.casefold(),c)
    meta={k:(canonical[sg_report.ALIASES.get(c.strip().casefold(),c.strip()).casefold()],r) for k,(c,r) in meta.items()}
    unresolved=[x for x in log if x.startswith('AMBIGUOUS') or x.startswith('IGNORE') and ('missing mask' in x or 'missing MAX image' in x)]
    out.mkdir(parents=True,exist_ok=False);(out/'Control_images').mkdir();technical=out/'Technical_data';technical.mkdir();(technical/'Scan.txt').write_text('\n'.join(log),encoding='utf-8')
    rows=[];gs=[];qc=[];comparisons=[];errors=[];used={}; audits=[]; progressive_details=[]; halfmax_rows=[]
    # Corrections: a sg_corrections.Store (checked against image, mask and automatic maxima) or a plain {image: edits} dict.
    store=edits if isinstance(edits,sg_corrections.Store) else None;applied={};cstatus={};v7sigs={signature(s)}
    for i,p in enumerate(pp,1):
        name=p.signal.relative_to(folder).as_posix();progress(f'{i}/{len(pp)} : {name}')
        try:
            a,m,sx,sy=load(p,s)
            if store is not None:
                ids=(sg_manifest.sha256(p.signal),sg_manifest.sha256(p.mask))
                d=compute(a,m,sx,sy,s,name,resolve=lambda fp,n:store.resolve(name,*ids,fp,n,v7sigs))
            else:d=compute(a,m,sx,sy,s,name,(edits or {}).get(name,{}))
            cstatus[name]=d['corrections_status']
            if d['applied_edits'].get('add') or d['applied_edits'].get('remove'):applied[name]=d['applied_edits']
            r,g,_,_,info=d['results'][selected_result(s)]
            if not r:raise ValueError('No included cells')
            prefix=f'{runid}_{i:04d}'
            selected_mode='Conservative' if not s.split else s.split_method
            for mode in (('Conservative','Watershed','Progressive split','Raw maxima') if qc_mode=='All views' else (selected_mode,)) if draw_qc else ():
                render(d,mode,labels=mode!='Raw maxima').save(out/'Control_images'/f'{prefix}_{mode.replace(" ","_")}.png')
            if draw_qc:render(d,'Original',labels=False,points=False).save(out/'Control_images'/f'{prefix}_Original.png')
            if s.half_max:
                hrows,hreg=sg_halfmax.measure(d,g,s,sx,sy)
                if draw_qc:sg_halfmax.control_image(d,hreg).save(out/'Control_images'/f'{prefix}_Half-max_EXPERIMENTAL.png')
            q0,q1,q2=[z[-1] for z in d['results'][:3]];halfmax_rows+=hrows if s.half_max else [];comparisons.append([name,q0['count'],q0['measured'],q1['measured'],q1['estimated'],q0['clusters']]);rows+=r;gs+=g;used[name]=meta[name];audits+=d['audit_rows'];progressive_details+=d['cluster_details'];ac=d['audit_counts'];qc.append({'QC prefix':prefix,'Image':name,'Mask':p.mask.relative_to(folder).as_posix(),'Source':p.source,**info,'Raw engine maxima':len(d['raw_peaks']),'Outside cells':ac.get('Outside Cellpose cells',0),'Excluded border cell':ac.get('Excluded border cell',0),'Intensity/contrast rejected':ac.get('Intensity or local contrast filter',0),'Shape count rejected':ac.get('Shape count filter',0),'Manual removals':ac.get('Manual removal',0),'Manual additions counted':ac.get('Manual addition counted',0),'Manual additions excluded':ac.get('Manual addition excluded',0),'Progressive measured':q2['measured'],'Progressive estimated':q2['estimated'],'Manual corrections':d['corrections_status']})
        except Exception as e:errors.append(f'{name} | {type(e).__name__}: {e}')
    (technical/'Errors.txt').write_text('\n'.join(errors) or 'No errors.',encoding='utf-8')
    if not rows:raise ValueError(f'No cells analyzed. See {technical / "Errors.txt"}')
    hierarchy=exp.image_meta(used,experiment)
    for p in pp:
        key=p.signal.relative_to(folder).as_posix()
        if key in hierarchy:hierarchy[key]['signal_sha256']=hashlib.sha256(p.signal.read_bytes()).hexdigest()
    used={k:(m['condition'],m['experiment']) for k,m in hierarchy.items()}
    names=sg_report.order(used);rows.sort(key=lambda r:(names.index(used[r[0]][0]),r[0],r[1]));names,by,stats,reps=sg_report.report(out,rows,used,independent and not errors and not unresolved,block_reason='Input failures or unresolved file pairs: review Run details.' if errors or unresolved else '',method=method,hierarchy=hierarchy,experiment=experiment)
    settings={'Stress induction':method,'Manual correction images':len(applied),'Version':'Tomadi V10 PROVISIONAL','Run ID':runid,'Created local':datetime.datetime.now().astimezone().isoformat(),'Control images':qc_mode,'Engine':s.engine,'Fiji jar':det.find_fiji(s.fiji_dir)[1] if s.engine=='Fiji native' else '', 'Mode':s.split_method+' estimated' if s.split else 'Conservative',**{k:v for k,v in asdict(s).items() if k!='half_max'},'Count rule':'Selected engine peaks; raw intensity and local contrast filters; optional shape filter for single-peak regions; manual edits; inside accepted cell','Size rule':'8-connected threshold components; isolated areas measured; optional watershed or progressive threshold resolved cores then intensity-guided growth. Split areas estimated, core area separately reported.','Errors':len(errors),'Unresolved file pairs':len(unresolved),'Independent biological replicates confirmed':independent,'Statistical tests suppressed if incomplete inputs':bool(errors or unresolved)}
    settings.update({'Experiment name':experiment['name'],'Experiment ID':experiment['id'],'Cell passage':experiment['passage'],'Acquisition date':experiment['date'],'Statistical design':experiment['design'],'Statistical method':experiment['test'],'Comparison scope':experiment['comparisons'],'Plot level':experiment['plot_level'],'Hierarchy warning':exp.issue(hierarchy),'Aggregation':'Pool eligible cells per well; equal weight to eligible wells per experiment.'})
    if experiment.get('stars',exp.DEFAULT['stars'])!=exp.DEFAULT['stars']:settings['Graph stars']=experiment['stars']   # V10.3: written only when not the default (the figure notes always say which test gave the stars)
    # EXPERIMENTAL option recorded only when used: with it off, every export stays as in V7.
    if s.half_max:settings['Half-max area (EXPERIMENTAL)']='On: see '+sg_halfmax.WORKBOOK
    # V10 output choice, recorded only when some files are unticked (default run: exports as in V7).
    if outputs!=sg_outputs.ALL:
        settings['Outputs written']='; '.join(sg_outputs.OUTPUTS[k][0] for k in outputs)+'; '+sg_outputs.ALWAYS
        if not draw_qc:settings['Control images']='Not written'
    if s.engine=='Fiji native':settings['Fiji jar SHA256']=hashlib.sha256(Path(settings['Fiji jar']).read_bytes()).hexdigest()
    sg_results_v5.export_all(out,rows,gs,settings,used,names,by,stats,reps,qc,comparisons,log,errors,applied,audits,progressive_details,hierarchy=hierarchy)
    if s.half_max:sg_halfmax.export(out,halfmax_rows,used,settings)
    sg_prism.export(out,runid,method,names,by,reps,stats,used,matched=experiment['design']=='Matched',hierarchy=hierarchy,experiment=experiment,settings=settings)
    exp.archive(out,runid,rows,hierarchy,settings,experiment,not bool(errors or unresolved),independent)
    # Graph filenames become unique after Excel has embedded the images.
    for file in (out/'Graphs').iterdir():
        if file.is_file():file.rename(file.with_name(runid+'_'+file.name))
    for fname in ('Scan.txt','Errors.txt'):
        (technical/fname).unlink(missing_ok=True)
    return (len(rows),sum(r[2] for r in rows),len(errors)),{'settings':settings,'used':used,'errors':errors,'applied':applied,'corrections':cstatus}

def gui():
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox
    from PIL import ImageTk
    import sg_theme as theme
    root=tk.Tk();root.title('SG Analyser Tomadi V10 | XULAB');root.geometry(f'{min(1440,root.winfo_screenwidth()-40)}x{min(880,root.winfo_screenheight()-90)}+10+10');root.minsize(1000,640)   # V10: never larger than the screen (bottom bar was hidden behind the taskbar)
    style,family=theme.install(root)
    bg=theme.BG; panel=theme.PANEL; fg=theme.FG; teal=theme.ACCENT
    # Compact original vector-like logo: microscopy field with fluorescent granules.
    logo=Image.new('RGBA',(48,48),(16,27,42,255));ld=ImageDraw.Draw(logo);ld.ellipse((3,3,44,44),fill='#193f51',outline='#36d4ba',width=2)
    for x,y,r in [(15,16,4),(29,13,3),(33,27,6),(17,32,5),(23,23,2)]:ld.ellipse((x-r,y-r,x+r,y+r),fill='#36d4ba' if r>3 else '#f7d36b')
    assets=Path(__file__).resolve().parent
    try:logo=Image.open(assets/'app_icon.png').convert('RGBA').resize((52,52),Image.Resampling.LANCZOS)
    except OSError:pass
    logo_photo=ImageTk.PhotoImage(logo);root.iconphoto(True,logo_photo)
    try:root.configure(cursor=cursor_spec(assets/'arrow.cur') or '')   # V10: app-wide pointer in the style of the image cursors
    except tk.TclError:pass
    if os.name=='nt':
        try:root.iconbitmap(str(assets/'app_icon.ico'))
        except tk.TclError:pass
    cond_badge=tk.StringVar(value='Conditions…')
    # V10 '⚙ Display…': what is shown under the images and which views the panels offer (display only).
    import sg_display
    info_parts={};display_prefs=[dict(sg_display.DEFAULT)]
    def show_info():info.set(sg_display.info_text(info_parts,display_prefs[0]))
    def apply_display():
        p=display_prefs[0]
        if p['legend']:swatches.pack(side='left')
        else:swatches.pack_forget()
        if p['hints']:hints.pack(side='right',after=gear)
        else:hints.pack_forget()
        for b,vr in zip(view_boxes,(left,right)):
            vals=[x for x in sg_display.VIEWS if x in p['views']]
            if vr.get() not in vals:vals.append(vr.get())
            b['values']=vals
        show_info()
    def display_dialog():
        def apply(new):display_prefs[0]=new;save_cfg(display=new);apply_display()
        sg_display.dialog(root,display_prefs[0],apply)
    # V10: files written by the batch (sg_outputs); last choice and named configurations kept in the user config.
    def saved_outputs():
        try:return sg_outputs.clean(load_cfg().get('outputs',sg_outputs.ALL))
        except (ValueError,TypeError):return sg_outputs.ALL
    out_choice=[sg_outputs.ALL];outputs_label=tk.StringVar(value='Outputs: All outputs …')   # read from the config below
    def outputs_dialog():
        if busy:return
        import sg_outputs_ui
        def apply(keys,profiles):
            out_choice[0]=sg_outputs.clean(keys);outputs_label.set('Outputs: '+sg_outputs.describe(keys)+' …')
            save_cfg(outputs=list(keys),output_profiles={n:list(v) for n,v in profiles.items()})
        prof=load_cfg().get('output_profiles',{});prof=prof if isinstance(prof,dict) else {}
        sg_outputs_ui.dialog(root,out_choice[0],{n:v for n,v in prof.items() if isinstance(v,list)},apply)
    detections={}   # V10: how each image's condition was found (sg_conditions); conflict/ambiguous/unknown block the batch
    folder=None;last_output=None;pp=[];log=[];meta={};cache={};d=None;pending=None;busy=False;photos=[];center=[.5,.5];q=queue.Queue();current=None;edits=sg_corrections.Store();ids_cache={};undo_stack=[];preview_signature=None
    experiment=dict(exp.DEFAULT);exp_label=tk.StringVar(value='Experiment not set')
    defaults={'prominence':30,'threshold':45,'min_pixels':1,'count_min':0,'channel':2,'zoom':1,'bright':100,'bg_radius':8,'local_min':0,'max_pixels':0}
    v={k:tk.IntVar(value=val) for k,val in defaults.items()}
    edge=tk.BooleanVar();split=tk.BooleanVar();split_method=tk.StringVar(value='Watershed');contours=tk.BooleanVar(value=True);points=tk.BooleanVar(value=True);independent=tk.BooleanVar();pix=tk.StringVar();cond=tk.StringVar();rep=tk.StringVar();status=tk.StringVar(value='Choose your data folder.');info=tk.StringVar();filetext=tk.StringVar();left=tk.StringVar(value='Original');right=tk.StringVar(value='Conservative');selection=tk.StringVar();ftext=tk.StringVar(value='No folder selected')
    engine=tk.StringVar(value='Fiji native');fiji_dir=tk.StringVar();strict=tk.BooleanVar();peakedge=tk.BooleanVar();corrected_area=tk.BooleanVar();reject_shape=tk.BooleanVar();half_max=tk.BooleanVar();sigmin=tk.DoubleVar(value=.7);sigmax=tk.DoubleVar(value=2.0);circ=tk.DoubleVar(value=0.0);editmode=tk.StringVar(value='Navigate');method_var=tk.StringVar(value='Not specified');qc_mode=tk.StringVar(value='Essential');
    config=Path.home()/'.sg_tomhadi_v4.json'
    def load_cfg():
        try:d=json.loads(config.read_text());return d if isinstance(d,dict) else {}
        except Exception:return {}
    def save_cfg(**kv):
        try:config.write_text(json.dumps({**load_cfg(),**kv}))
        except OSError:pass
    out_choice[0]=saved_outputs();outputs_label.set('Outputs: '+sg_outputs.describe(out_choice[0])+' …')
    display_prefs[0]=sg_display.clean(load_cfg().get('display'))
    try:
        fiji_dir.set(load_cfg().get('fiji_dir',''))
        if fiji_dir.get():engine.set('Fiji native');v['prominence'].set(30)
    except Exception:pass
    top=ttk.Frame(root,padding=(12,8));top.pack(fill='x');ttk.Label(top,image=logo_photo).pack(side='left',padx=(0,8));ttk.Label(top,text='SG Analyser Tomadi V10',style='Header.TLabel').pack(side='left');ttk.Label(top,text='    STRESS GRANULE IMAGING',style='Subtle.TLabel').pack(side='left');ttk.Label(top,text='XULAB',style='Brand.TLabel').pack(side='right',padx=(18,2));ttk.Button(top,style='Accent.TButton',text='Open dataset…',command=lambda:open_folder()).pack(side='right');ttk.Button(top,text='Several folders…',command=lambda:open_folders()).pack(side='right',padx=6);ttk.Button(top,text='Detect cells (Cellpose)…',command=lambda:segment_cells()).pack(side='right')
    ttk.Label(root,textvariable=ftext,padding=(12,0),style='Subtle.TLabel').pack(fill='x')
    nav=ttk.Frame(root,padding=(12,4));nav.pack(fill='x');ttk.Button(nav,text='◀',width=3,command=lambda:step(-1)).pack(side='left');combo=ttk.Combobox(nav,textvariable=selection,state='readonly',width=55);combo.pack(side='left',fill='x',expand=True,padx=4);combo.bind('<<ComboboxSelected>>',lambda e:change_image());ttk.Button(nav,text='▶',width=3,command=lambda:step(1)).pack(side='left');ttk.Button(nav,text='File report',command=lambda:show_log()).pack(side='left',padx=5);ttk.Button(nav,text='Maxima audit',command=lambda:show_audit()).pack(side='left',padx=3)
    ttk.Label(root,textvariable=filetext,padding=(12,0),wraplength=1200,style='Subtle.TLabel').pack(fill='x')
    main=ttk.Frame(root,padding=(10,5));main.pack(fill='both',expand=True);main.columnconfigure(1,weight=1);main.columnconfigure(2,weight=1);main.rowconfigure(1,weight=1)
    sidebar=ttk.Frame(main,padding=(4,4));sidebar.grid(row=0,column=0,rowspan=2,sticky='nsw');ttk.Label(sidebar,text='ANALYSIS CONTROLS',style='Section.TLabel').pack(anchor='w',pady=(0,6))
    notebook=ttk.Notebook(sidebar);notebook.pack(fill='both',expand=True)
    tabs=[]; scroll_panes=[]
    for label in ['Detect','Local','Area','View','Edit']:
        page=ttk.Frame(notebook);notebook.add(page,text=label)
        pane=tk.Canvas(page,bg=bg,highlightthickness=0,width=294,height=1)
        scrollbar=ttk.Scrollbar(page,orient='vertical',command=pane.yview)
        scrollbar.pack(side='right',fill='y');pane.pack(side='left',fill='both',expand=True)
        pane.configure(yscrollcommand=scrollbar.set)
        tab=ttk.Frame(pane,padding=6);win=pane.create_window((0,0),window=tab,anchor='nw')
        tab.bind('<Configure>',lambda e,c=pane:c.configure(scrollregion=c.bbox('all')))
        pane.bind('<Configure>',lambda e,c=pane,w=win:c.itemconfigure(w,width=e.width))
        tabs.append(tab);scroll_panes.append((pane,tab))
    side=tabs[0]
    def slide(parent,label,k,lo,hi):
        f=ttk.Frame(parent);f.pack(fill='x',pady=(1,0));ttk.Label(f,text=label).pack(side='left');ttk.Spinbox(f,from_=lo,to=hi,textvariable=v[k],width=5).pack(side='right');tk.Scale(parent,from_=lo,to=hi,orient='horizontal',variable=v[k],showvalue=False,length=235,highlightthickness=0,sliderlength=14,bg=panel,fg=fg,troughcolor='#213a50',activebackground=teal,bd=0,sliderrelief='raised',width=9).pack(fill='x')
    def spin(parent,label,var,lo,hi,inc=1):
        f=ttk.Frame(parent);f.pack(fill='x',pady=4);ttk.Label(f,text=label).pack(side='left');ttk.Spinbox(f,from_=lo,to=hi,increment=inc,textvariable=var,width=7).pack(side='right')
    ttk.Label(side,text='Detection engine').pack(anchor='w');ec=ttk.Combobox(side,textvariable=engine,values=['Fiji native','Local multiscale','Legacy Python'],state='readonly',width=24);ec.pack(fill='x');ec.bind('<<ComboboxSelected>>',lambda e:engine_changed())
    ttk.Button(side,text='Connect Fiji installation…',command=lambda:connect_fiji()).pack(fill='x',pady=4)
    ttk.Button(side,text='Fiji reference settings',command=lambda:fiji_reference()).pack(fill='x',pady=2)
    ttk.Label(side,text='For Fiji-matched prominence, connect Fiji and use Fiji native. Local uses different units.',wraplength=230).pack(anchor='w')
    slide(side,'Prominence','prominence',1,255);slide(side,'Min. raw intensity','count_min',0,255);slide(side,'Min. local contrast','local_min',0,100)
    ttk.Checkbutton(side,text='Strict maxima (Fiji only)',variable=strict).pack(anchor='w');ttk.Checkbutton(side,text='Exclude edge maxima',variable=peakedge).pack(anchor='w');spin(side,'Channel if MERGED',v['channel'],1,9)
    side=tabs[1]
    spin(side,'Background radius (px)',v['bg_radius'],0,40);spin(side,'Min. spot sigma (px)',sigmin,.3,6,.1);spin(side,'Max. spot sigma (px)',sigmax,.3,6,.1)
    ttk.Label(side,text='Local engine: radius 0 disables background subtraction; sigma controls spot scale.',wraplength=230).pack(anchor='w',pady=4)
    side=tabs[2]
    slide(side,'Area threshold','threshold',1,255);slide(side,'Min. area (pixels)','min_pixels',1,100);spin(side,'Max. area (0 = off)',v['max_pixels'],0,100000);spin(side,'Min. circularity (0 = off)',circ,0,1,.05)
    ttk.Checkbutton(side,text='Measure on corrected signal',variable=corrected_area).pack(anchor='w');ttk.Checkbutton(side,text='Reject isolated shape failures\nfrom count too',variable=reject_shape).pack(anchor='w')
    f=ttk.Frame(side);f.pack(fill='x',pady=4);ttk.Label(f,text='µm/pixel (blank = TIFF)').pack(side='left');ttk.Entry(f,textvariable=pix,width=9).pack(side='right')
    ttk.Checkbutton(side,text='Exclude border cells',variable=edge).pack(anchor='w')
    ttk.Label(side,text='Optional separation method').pack(anchor='w',pady=(5,0))
    ttk.Combobox(side,textvariable=split_method,values=['Watershed','Progressive split',PROG2,HALF_MAX],state='readonly',width=22).pack(fill='x')
    ttk.Checkbutton(side,text='Export estimated split areas',variable=split,command=lambda:right.set(split_method.get() if split.get() else 'Conservative')).pack(anchor='w')
    ttk.Label(side,text='Progressive: isolate all peaks at higher thresholds, then grow cores inside the original mask. Unresolved clusters stay unmeasured.',wraplength=230).pack(anchor='w',pady=3)
    hm_box=ttk.Checkbutton(side,text='Half-max area (EXPERIMENTAL,\nextra workbook, Watershed only)',variable=half_max);hm_box.pack(anchor='w',pady=(4,0))
    def halfmax_box(*_):
        on=split_method.get()=='Watershed';hm_box.state(['!disabled'] if on else ['disabled'])
        if not on and half_max.get():half_max.set(False)
    split_method.trace_add('write',halfmax_box);halfmax_box()
    ttk.Label(side,text='Area limits affect size by default. Shape count filter only rejects single-peak regions above the area threshold. Merged objects are not rejected by this filter.',wraplength=235).pack(anchor='w',pady=8)
    side=tabs[3]
    slide(side,'Linked zoom','zoom',1,8);slide(side,'Brightness (%)','bright',50,400);ttk.Checkbutton(side,text='Cellpose outlines',variable=contours).pack(anchor='w');ttk.Checkbutton(side,text='Granule centers',variable=points).pack(anchor='w');ttk.Label(side,text='Display settings never change measurements.',wraplength=230).pack(anchor='w',pady=6)
    edit_tab=tabs[4]
    ttk.Label(edit_tab,text='MANUAL REVIEW',style='Section.TLabel').pack(anchor='w',pady=4)
    edit_box=ttk.Combobox(edit_tab,textvariable=editmode,values=['Navigate','Add granule','Remove granule'],state='readonly',width=24);edit_box.pack(fill='x',pady=4)
    ttk.Label(edit_tab,text='Navigate: click and drag either image.\nAdd/remove: click a spot. Right-drag pans in any mode. Edits are tied to this image, its mask and its automatic maxima: they stay active when only area or separation settings change.',wraplength=235).pack(anchor='w',pady=5)
    f=ttk.Frame(edit_tab);f.pack(fill='x',pady=4);ttk.Button(f,text='Undo',command=lambda:undo()).pack(side='left',fill='x',expand=True);ttk.Button(f,text='Clear image',command=lambda:clear_edits()).pack(side='left',fill='x',expand=True)
    ttk.Button(edit_tab,text='Reapply valid points…',command=lambda:reapply_points()).pack(fill='x',pady=2)
    ttk.Button(edit_tab,text='Save corrections',command=lambda:save_edits()).pack(fill='x',pady=4)
    # Keep reset visible; controls can scroll independently on smaller screens.
    notebook.pack_forget()
    ttk.Button(sidebar,text='Reset settings',command=lambda:reset()).pack(side='bottom',fill='x',pady=2)
    ttk.Label(sidebar,textvariable=editmode,foreground=teal).pack(side='bottom',anchor='w',pady=3)
    notebook.pack(fill='both',expand=True)
    def bind_scroll(widget,pane):
        if not isinstance(widget,(ttk.Spinbox,ttk.Combobox,tk.Scale)):
            widget.bind('<MouseWheel>',lambda e,c=pane:c.yview_scroll(-max(1,abs(e.delta)//120) if e.delta>0 else max(1,abs(e.delta)//120),'units'),add='+')
            widget.bind('<Button-4>',lambda e,c=pane:c.yview_scroll(-1,'units'),add='+')
            widget.bind('<Button-5>',lambda e,c=pane:c.yview_scroll(1,'units'),add='+')
        for child in widget.winfo_children():bind_scroll(child,pane)
    for pane,tab in scroll_panes:bind_scroll(pane,pane)
    canv=[];view_boxes=[]
    for i,vr in enumerate((left,right),1):
        cb=ttk.Combobox(main,textvariable=vr,values=['Original','Background corrected','Spot response (4x)','Raw maxima','Maxima','Threshold','Conservative','Watershed','Progressive split',HALF_MAX],state='readonly');view_boxes.append(cb);cb.grid(row=0,column=i,sticky='ew',padx=3,pady=3)
        viewport=ttk.Frame(main,style='Viewport.TFrame',padding=9);viewport.grid(row=1,column=i,sticky='nsew',padx=5,pady=(0,3));c=tk.Canvas(viewport,bg=theme.VIEW,highlightthickness=0,width=1,height=1);c.pack(fill='both',expand=True);canv.append(c);c.bind('<Configure>',lambda e:schedule_draw());c.bind('<ButtonPress-1>',lambda e,j=i-1:mouse_press(e,j));c.bind('<B1-Motion>',lambda e,j=i-1:mouse_drag(e,j));c.bind('<ButtonRelease-1>',lambda e,j=i-1:mouse_release(e,j));c.bind('<ButtonPress-3>',lambda e,j=i-1:mouse_press(e,j,True));c.bind('<B3-Motion>',lambda e,j=i-1:mouse_drag(e,j));c.bind('<ButtonRelease-3>',lambda e,j=i-1:mouse_release(e,j,True));c.bind('<MouseWheel>',lambda e:v['zoom'].set(max(1,min(8,v['zoom'].get()+(1 if e.delta>0 else -1)))))
    main.pack_forget()
    # V10: legend with colour swatches (same colours as the image) instead of colour names.
    legend=ttk.Frame(root,padding=(12,3));swatches=ttk.Frame(legend);swatches.pack(side='left')
    gear=ttk.Button(legend,text='⚙ Display…',command=lambda:display_dialog());gear.pack(side='right',padx=(10,0))
    for color,label,kind in [('#1EA5FF','Cell contour','line'),('#F5414B','Above threshold','box'),('#23C869','Isolated area','box'),('#EB5FDC','Estimated split','box'),('#aaffaa','Counted (area measured)','ring'),('#ffb347','Counted, no area','ring'),('#f7a2ef','Counted, split area','ring'),('#66eaff','Manual addition','ring')]:
        sw=tk.Canvas(swatches,width=14,height=14,bg=bg,highlightthickness=0);sw.pack(side='left',padx=(0,4))
        if kind=='box':sw.create_rectangle(2,2,12,12,fill=color,outline='')
        elif kind=='line':sw.create_rectangle(2,2,12,12,outline=color,width=2)
        else:sw.create_oval(3,3,11,11,outline=color,width=1.5)
        ttk.Label(swatches,text=label,style='Subtle.TLabel').pack(side='left',padx=(0,12))
    hints=ttk.Label(legend,text='Drag: pan  ·  Click: recenter or edit  ·  Right-drag: pan',style='Subtle.TLabel');hints.pack(side='right')
    legend.pack(side='bottom',fill='x')
    metric=ttk.Label(root,textvariable=info,padding=(12,4),style='Metric.TLabel',wraplength=1200);metric.pack(side='bottom',fill='x')
    bottom=ttk.Frame(root,padding=(12,4));bottom.pack(side='bottom',fill='x');ttk.Label(bottom,text='Condition :').pack(side='left');ttk.Entry(bottom,textvariable=cond,width=15).pack(side='left',padx=3);cond_btn=tk.Button(bottom,textvariable=cond_badge,command=lambda:conditions_dialog(),relief='flat',bd=0,padx=10,pady=3,font=(family,9,'bold'),cursor='hand2');cond_btn.pack(side='left',padx=(3,10));ttk.Label(bottom,text='Experiment override:').pack(side='left');ttk.Entry(bottom,textvariable=rep,width=12).pack(side='left',padx=3);ttk.Button(bottom,text='Save metadata',command=lambda:save_meta()).pack(side='left',padx=3);ttk.Checkbutton(bottom,text='Independent experiments confirmed',variable=independent).pack(side='left',padx=3)
    def method_values():
        custom=[m for m in load_cfg().get('custom_methods',[]) if isinstance(m,str) and m not in METHODS]
        return [*METHODS,*custom,OTHER_METHOD]
    last_method=[method_var.get()]
    method_var.trace_add('write',lambda *_:last_method.__setitem__(0,method_var.get()) if method_var.get()!=OTHER_METHOD else None)
    def other_method():
        # "Other…": ask for the lab's technique name, keep it in the list for next time (saved in the user config).
        if method_var.get()!=OTHER_METHOD:return
        from tkinter import simpledialog
        name=simpledialog.askstring('Other technique','Stress induction / technique name (1-40 characters):',parent=root)
        if name is None:method_var.set(last_method[0]);return
        try:name=clean_method(name)
        except ValueError as e:messagebox.showerror('Other technique',str(e));method_var.set(last_method[0]);return
        custom=[m for m in load_cfg().get('custom_methods',[]) if isinstance(m,str)]
        if name not in METHODS and name not in custom:save_cfg(custom_methods=custom+[name])
        method_var.set(name);last_method[0]=name;method_box['values']=method_values()
    exportbar=ttk.Frame(root,padding=(12,3));ttk.Label(exportbar,text='Stress induction (optional):').pack(side='left');method_box=ttk.Combobox(exportbar,textvariable=method_var,values=method_values(),state='readonly',width=25);method_box.pack(side='left',padx=6);method_box.bind('<<ComboboxSelected>>',lambda e:other_method());ttk.Label(exportbar,text='QC images:').pack(side='left',padx=(14,3));ttk.Combobox(exportbar,textvariable=qc_mode,values=['Essential','All views'],state='readonly',width=13).pack(side='left');ttk.Button(exportbar,text='Experiment…',command=lambda:experiment_dialog()).pack(side='left',padx=8);ttk.Label(exportbar,textvariable=exp_label,style='Subtle.TLabel').pack(side='left',padx=4)
    runbtn=ttk.Button(bottom,style='Accent.TButton',text='Run batch analysis',command=lambda:start_batch());runbtn.pack(side='right');outputs_btn=ttk.Button(bottom,textvariable=outputs_label,command=lambda:outputs_dialog());outputs_btn.pack(side='right',padx=6);status_label=ttk.Label(root,textvariable=status,padding=(12,4),wraplength=1200);status_label.pack(side='bottom',fill='x')
    for widget in (legend,metric,bottom,status_label):widget.pack_forget()
    for widget in (status_label,bottom,exportbar,metric,legend):widget.pack(side='bottom',fill='x')
    main.pack(fill='both',expand=True)
    def settings():
        x=Settings(v['prominence'].get(),v['threshold'].get(),v['min_pixels'].get(),v['count_min'].get(),v['channel'].get(),edge.get(),split.get(),float(pix.get().replace(',','.')) if pix.get().strip() else None,engine.get(),fiji_dir.get(),strict.get(),peakedge.get(),v['bg_radius'].get(),sigmin.get(),sigmax.get(),v['local_min'].get(),corrected_area.get(),v['max_pixels'].get(),circ.get(),reject_shape.get(),split_method.get(),half_max.get())
        return check_settings(x)
    def engine_changed():
        v['prominence'].set(3 if engine.get()=='Local multiscale' else 30)
        if engine.get()=='Fiji native' and not fiji_dir.get():connect_fiji()
        schedule()
    def fiji_reference():
        if busy:return
        if not fiji_dir.get():
            connect_fiji();return
        engine.set('Fiji native');v['prominence'].set(30);v['count_min'].set(0);v['local_min'].set(0);strict.set(False);peakedge.set(False);reject_shape.set(False);edge.set(False);split.set(False);corrected_area.set(False);schedule()
    def connect_fiji():
        if busy:return
        f=filedialog.askdirectory(title='Select Fiji.app installation folder')
        if not f:return
        try:
            exe,jar=det.find_fiji(f)
            # Actual smoke test, not just path validation.
            a=np.zeros((21,21),np.uint8);a[10,10]=200
            test=det.native_cached(a.tobytes(),a.shape,30,False,False,exe,jar,Path(jar).stat().st_mtime)
            if (10,10) not in test:raise RuntimeError('Native test did not return expected maximum.')
            fiji_dir.set(f);save_cfg(fiji_dir=f);fiji_reference();messagebox.showinfo('Fiji connected',f'Native MaximumFinder smoke test passed.\n{Path(jar).name}\nReference counting settings applied (prominence 30, optional count filters off).')
        except Exception as e:messagebox.showerror('Fiji connection failed',str(e))
    def identity(p):
        # SHA-256 of signal and mask, recomputed if a file changes on disk.
        a_,b_=p.signal.stat(),p.mask.stat();k=(p,a_.st_mtime_ns,a_.st_size,b_.st_mtime_ns,b_.st_size)
        if k not in ids_cache:ids_cache[k]=(sg_manifest.sha256(p.signal),sg_manifest.sha256(p.mask))
        return ids_cache[k]
    def resolver(p,key,s,store=None):
        ids=identity(p);store=edits if store is None else store
        return lambda fp,n:store.resolve(key,*ids,fp,n,[signature(s)])
    def reapply_points():
        if busy or d is None or current is None or combo.current()<0:return
        if preview_signature!=signature(settings()):status.set('Wait until preview is updated.');return
        ids=identity(pp[combo.current()]);fp=d['auto_fingerprint'];src=edits.inactive_sources(current,*ids,fp)
        if not src:messagebox.showinfo('Reapply valid points','This image has no inactive corrections.');return
        try:_,r=edits.reapply(current,src[0],*ids,fp,d['auto_peaks'],d['m'],dry_run=True)
        except ValueError as e:messagebox.showwarning('Reapply valid points',str(e));return
        kind,ref=src[0]
        what='the V7 corrections file (original settings unknown)' if kind=='legacy' else f"the correction saved {ref['modified']}"+(' on a DIFFERENT image or mask file' if (ref['signal_sha256'],ref['mask_sha256'])!=tuple(ids) else '')
        more=f'\n({len(src)-1} older inactive correction(s) are not used.)' if len(src)>1 else ''
        if not messagebox.askyesno('Reapply valid points',f"Copy the still-valid points of {what} onto the current detection?\n\nRemovals kept: {r['removals kept']} (dropped: {r['removals dropped']}, maximum no longer detected)\nAdditions kept: {r['additions kept']} (dropped: {r['additions dropped']}, already detected or outside cells){more}\n\nThe original correction is kept unchanged. Review the image afterwards."):return
        edits.reapply(current,src[0],*ids,fp,d['auto_peaks'],d['m']);refresh()
    def save_edits():
        if folder is None or busy:return
        try:
            path=folder/sg_corrections.FILENAME;edits.save(path);status.set('Corrections saved: '+str(path))
        except Exception as e:messagebox.showerror('Save failed',str(e))
    def undo():
        if busy or current is None:return
        if d is None or combo.current()<0:return
        key=(current,d['auto_fingerprint']);i=next((i for i in range(len(undo_stack)-1,-1,-1) if undo_stack[i][:2]==key),None)
        if i is not None:
            k,fp,prev=undo_stack.pop(i);e=edits.find(k,*identity(pp[combo.current()]),fp)
            if e is not None:e['add'],e['remove']=prev['add'],prev['remove'];edits.touch(e)
            refresh()
    def clear_edits():
        if busy or current is None:return
        if messagebox.askyesno('Clear corrections','Clear ALL corrections of this image (every detection, including entries from a V7 file)?'):
            edits.clear(current);undo_stack[:]=[u for u in undo_stack if u[0]!=current];refresh()
    def show_log():
        w=tk.Toplevel(root);w.configure(bg=bg);w.title('File scan report');w.geometry('1000x500');t=tk.Text(w,wrap='word',bg=panel,fg=fg,insertbackground=fg,relief='flat',padx=12,pady=10);t.pack(fill='both',expand=True);t.insert('1.0','\n'.join(log));t.config(state='disabled')
    def calibration_assistant():
        import sg_calibration_ui
        if busy:return
        def apply(p,i):
            v['prominence'].set(p);v['count_min'].set(i);status.set(f'Calibration applied: prominence {p}, min. raw intensity {i} (report: tomadi_calibration.json).')
        sg_calibration_ui.open_assistant(root,theme,folder,pp,meta,settings,apply,load)
    def show_audit():
        if d is None:return
        if busy:return
        ss=settings()
        if preview_signature!=signature(ss):messagebox.showwarning('Audit','Wait for the preview to update.');return
        snapshot=d;ac=snapshot['audit_counts'];raw=len(snapshot['raw_peaks']);count=snapshot['results'][0][-1]['count']
        w=tk.Toplevel(root);w.configure(bg=bg);w.title('Maxima audit');w.geometry('640x460')
        ttk.Label(w,text=f'{ss.engine}: {raw} raw → {count} counted',style='Metric.TLabel',wraplength=600).pack(padx=12,pady=8,anchor='w')
        t=tk.Text(w,wrap='word',height=14,bg=panel,fg=fg,insertbackground=fg,relief='flat',padx=12,pady=10);t.pack(fill='both',expand=True,padx=12,pady=4)
        import sg_audit
        t.insert('1.0',sg_audit.summary(snapshot))
        t.configure(state='disabled')
        def save_audit():
            if d is None or busy:return
            f=filedialog.askdirectory(title='Export current-image Fiji audit');
            if not f:return
            path=sg_audit.export(f,snapshot,ss,run_id())
            messagebox.showinfo('Audit saved',str(path),parent=w)
        def compare_list():
            if ss.engine!='Fiji native':messagebox.showwarning('Comparison','Use Fiji native for a reference comparison.',parent=w);return
            f=filedialog.askopenfilename(parent=w,title='Fiji Find Maxima List saved as CSV or TSV',filetypes=[('Fiji table','*.csv *.tsv *.txt'),('All files','*.*')])
            if not f:return
            try:
                text,only_fiji,only_app=sg_audit.compare(f,snapshot)
                t.config(state='normal');t.insert('end','\n\n'+text);t.config(state='disabled');t.see('end')
                if messagebox.askyesno('Comparison',text+'\nSave coordinate differences?',parent=w):
                    dest=filedialog.askdirectory(parent=w,title='Save comparison folder')
                    if dest:messagebox.showinfo('Saved',str(sg_audit.save_comparison(dest,run_id(),text,only_fiji,only_app,snapshot['m'])),parent=w)
            except Exception as exc:messagebox.showerror('Comparison failed',str(exc),parent=w)
        buttons=ttk.Frame(w);buttons.pack(fill='x',padx=12,pady=8)
        ttk.Button(buttons,text='Export exact signal and coordinates',command=save_audit).pack(side='left')
        ttk.Button(buttons,text='Compare Fiji List…',command=compare_list).pack(side='left',padx=5)
    def store_current():
        if current is not None and cond.get().strip():
            new=' '.join(cond.get().split())
            if current in detections and new!=meta.get(current,('',))[0]:detections[current]=sg_conditions.Detection(new,'manual','typed')
            meta[current]=(new,rep.get().strip());update_badge()
    glow_state=[0,None]
    def update_badge():
        # V10: orange pulsing button while some images have no condition chosen; the batch is blocked until then.
        n=len(sg_conditions.blocking(detections));t=sum(d.status=='typo' for d in detections.values())
        cond_badge.set(f'⚠ Conditions: {n} image(s) to check' if n else 'Conditions…'+(f' ({t} typo corrected)' if t else ''))
        if glow_state[1] is not None:root.after_cancel(glow_state[1]);glow_state[1]=None
        def pulse():
            glow_state[0]^=1;cond_btn.configure(bg='#ff9d3c' if glow_state[0] else '#7a4a1c',fg='#0b1322' if glow_state[0] else '#ffe2c4',activebackground='#ffb366')
            glow_state[1]=root.after(550,pulse)
        if n:pulse()
        else:cond_btn.configure(bg=panel,fg=fg,activebackground=theme.BORDER,activeforeground=fg)
    def remember_alias(spelling,name):
        aliases=load_cfg().get('condition_aliases',{});aliases=aliases if isinstance(aliases,dict) else {}
        aliases[sg_conditions.norm(spelling)]=name;save_cfg(condition_aliases=aliases)
    def conditions_dialog():
        if busy or folder is None:return
        store_current()
        import sg_conditions_ui
        def apply(changes):
            for k,v in changes.items():
                detections[k]=sg_conditions.Detection(v,'manual',detections[k].source);meta[k]=(v,meta[k][1])
            if current in meta:cond.set(meta[current][0])
            update_badge();status.set(f'Conditions applied ({len(changes)} image(s) changed).' if changes else 'Conditions unchanged.')
        sg_conditions_ui.dialog(root,theme,detections,meta,apply,condition_aliases(),remember_alias)
    def open_folders():
        # V10: several folders at once (e.g. one per amino acid). They are read as one dataset under their common
        # folder, without copying or merging anything; the user is responsible for them belonging together.
        if busy:return
        import sg_winpick
        try:chosen=sg_winpick.pick_folders(sg_winpick.window_handle(root),initial=folder)
        except Exception:chosen=sg_winpick.pick_folders_fallback(filedialog.askdirectory,messagebox.askyesno)
        if not chosen:return
        try:base=sg_winpick.common_root(chosen)
        except ValueError as e:messagebox.showerror('Several folders',str(e));return
        open_folder(base,None if len(chosen)==1 else chosen)
    def offer_cellpose(new,only,asked=False):
        """V10 optional Cellpose: proposes to segment the images that have no cell mask (sg_cellpose). True if started."""
        nonlocal busy
        try:
            import sg_cellpose
            todo=sg_cellpose.missing(new,only)
        except Exception:return False
        if not todo:
            if asked:messagebox.showinfo('Cellpose','Every image of this dataset already has a cell mask.')
            return False
        names='\n'.join(x.name for x in todo[:8])+('\n…' if len(todo)>8 else '')
        if not messagebox.askyesno('Cell masks',f'{len(todo)} image(s) have no cell mask:\n{names}\n\nSegment them now with Cellpose (same default settings as Cellpose_Auto_V4)? A _cp_masks.tif is written next to each image; nothing is replaced.'):return False
        ok,why=sg_cellpose.available()
        if not ok:messagebox.showwarning('Cellpose',why);return False
        busy=True;runbtn.config(state='disabled');status.set('Cellpose: loading the model (first use downloads it, about 1 GB)…')
        def worker():
            try:q.put(('cellpose',(new,only,sg_cellpose.run(new,todo,progress=lambda i,n,msg:q.put(('progress',msg))))))
            except Exception:q.put(('error',traceback.format_exc()))
        threading.Thread(target=worker,daemon=True).start();root.after(100,poll);return True
    def segment_cells():
        if busy:return
        f=filedialog.askdirectory(title='Folder with images to segment',initialdir=str(folder or ''))
        if f:offer_cellpose(Path(f),None,True)
    def open_folder(base=None,only=None):
        nonlocal folder,pp,log,meta,cache,current,d,edits,experiment
        if busy:return
        if edits.has_any() and not messagebox.askyesno("Switch dataset","Switch dataset? Save corrections first if you want to keep them."):return
        f=base or filedialog.askdirectory(title='Folder containing TIFF and Cellpose masks')
        if not f:return
        if not messagebox.askyesno('Trusted files','Cellpose NPY files can execute code when loaded. Confirm these are trusted files from your lab.'):return
        try:
            new=Path(f);p,l=scan(new,only);det=detect_conditions(new,p);mm=get_meta(new,p,detections=det)
            if offer_cellpose(new,only):return   # V10: images without a cell mask can be segmented first (optional Cellpose)
            if not p:messagebox.showerror('No pairs','No valid pairs. See file report.');log=l;show_log();return
            folder,pp,log,meta,cache,current,d=new,p,l,mm,{},None,None;detections.clear();detections.update(det);update_badge();edits=sg_corrections.Store();ids_cache.clear();undo_stack.clear();
            experiment=load_experiment(new)
            independent.set(False);exp_label.set(experiment.get("id") or "Experiment not set")
            method_var.set(method_from_folder(new))
            edits=sg_corrections.Store.load(new/sg_corrections.FILENAME)
            if edits.notes:messagebox.showinfo('Manual corrections','\n'.join(edits.notes)+'\nCorrections made with the current settings are converted automatically. Others stay inactive until you use "Reapply valid points".')
            combo['values']=[f'{i+1:03d} | {x.signal.relative_to(folder).as_posix()}' for i,x in enumerate(pp)];combo.current(0);ftext.set((f'{len(only)} folders in {folder}: '+', '.join(Path(o).name for o in only) if only else str(folder))+f' — {len(pp)} pairs found / {sum(x.startswith(("IGNORE","AMBIGUOUS")) for x in log)} ignored or ambiguous entries');change_image()
        except Exception as e:messagebox.showerror('Error',str(e))
    def save_preset():
        """Every setting of the next batch, for sg_cli.py (same results). The Fiji folder is left out (computer-specific)."""
        if busy:return
        try:x=settings()
        except Exception as e:messagebox.showerror('Settings',str(e));return
        path=filedialog.asksaveasfilename(title='Save settings as preset',initialdir=folder,initialfile='tomadi_preset.json',defaultextension='.json',filetypes=[('Tomadi preset','*.json')])
        if not path:return
        import sg_preset,dataclasses
        try:sg_preset.save(path,dataclasses.replace(x,fiji_dir=''),method_var.get(),qc_mode.get(),independent.get(),experiment)
        except Exception as e:messagebox.showerror('Preset',str(e));return
        status.set('Preset saved: '+path)
    def save_meta():
        if busy or folder is None:return
        store_current();path=filedialog.asksaveasfilename(title='Save conditions',initialdir=folder,initialfile='conditions.csv',defaultextension='.csv',filetypes=[('CSV','*.csv')])
        if path:old.write_csv(Path(path),['Image','Condition','Replicate'],[[k,*vv] for k,vv in meta.items()]);status.set('Metadata saved: '+path)
    def change_image():
        nonlocal current,d
        if busy or combo.current()<0:return
        store_current();p=pp[combo.current()];current=p.signal.relative_to(folder).as_posix();cond.set(meta[current][0]);rep.set(meta[current][1]);center[:]=[.5,.5];filetext.set(f'Well / photo: {" / ".join(exp.well_photo(current)) or "unknown"}  |  Signal : {p.signal.name}  |  Mask: {p.mask.name}  |  {"G3BP1 only" if p.source=="g3bp1" else "selectable channel if multichannel"}');d=None;refresh()
    def step(n):
        if busy or not pp:return
        combo.current((combo.current()+n)%len(pp));change_image()
    def schedule(*args):
        nonlocal pending
        if busy or not pp:return
        if pending is not None:root.after_cancel(pending)
        pending=root.after(230,refresh)
    def refresh():
        nonlocal d,pending,preview_signature
        pending=None
        if busy or not pp or combo.current()<0:return
        try:
            s=settings();p=pp[combo.current()];key=(p,s.channel,s.pixel_um)
            if key not in cache:
                if len(cache)>6:cache.clear()
                cache[key]=load(p,s)
            a,m,sx,sy=cache[key];d=compute(a,m,sx,sy,s,current,resolve=resolver(p,current,s));preview_signature=signature(s);q0,q1,q2=[z[-1] for z in d['results'][:3]];info_parts.clear();info_parts.update({'cells':f"{q0['cells']} cells",'maxima':f"{len(d['raw_peaks'])} raw maxima → {q0['count']} counted",'isolated':f"Isolated: {q0['measured']}",'watershed':f"Watershed: {q1['measured']}",'progressive':f"Progressive: {q2['measured']}",'calibration':f"{sx:.4f} × {sy:.4f} µm/pixel"});show_info();status.set('Preview ready. Shared settings apply to all images.'+('' if d['corrections_status']=='None' else ' Manual corrections: '+d['corrections_status']+('. Use "Reapply valid points" to carry them over.' if d['corrections_status'].startswith('Inactive') else '.')));draw()
        except Exception as e:d=None;info.set('');status.set('Preview failed: '+str(e));draw()
    boxes=[None,None]; render_cache={}; render_source=None
    def draw():
        nonlocal render_source
        if render_source is not d:render_cache.clear();render_source=d
        photos.clear()
        for i,(c,vr) in enumerate(zip(canv,(left,right))):
            c.delete('all');cw=max(1,c.winfo_width());ch=max(1,c.winfo_height())
            if d is None:c.create_text(cw/2,ch/2,text='No image available',fill='white');continue
            try:z=max(1,v['zoom'].get());bright=v['bright'].get()/100
            except tk.TclError:return
            rk=(vr.get(),contours.get(),points.get(),bright)
            if rk not in render_cache:
                if len(render_cache)>=8:render_cache.clear()
                render_cache[rk]=render(d,*rk)
            im=render_cache[rk];w,h=im.size;ww=w/z;hh=h/z;x=max(0,min(w-ww,center[0]*w-ww/2));y=max(0,min(h-hh,center[1]*h-hh/2));crop=im.crop((round(x),round(y),round(x+ww),round(y+hh)));k=min(cw/crop.width,ch/crop.height);crop=crop.resize((max(1,int(crop.width*k)),max(1,int(crop.height*k))),Image.Resampling.NEAREST);photo=ImageTk.PhotoImage(crop);photos.append(photo);c.create_image(cw/2,ch/2,image=photo);boxes[i]=(cw/2-crop.width/2,ch/2-crop.height/2,crop.width,crop.height,x/w,y/h,ww/w,hh/h)
    def schedule_draw(*args):
        if not busy:root.after_idle(draw)
    drag_state={}
    def update_cursor(*_):
        mode=editmode.get();name={'Navigate':'navigate','Add granule':'add','Remove granule':'remove'}.get(mode,'navigate')
        for c in canv:
            try:c.configure(cursor=cursor_spec(assets/(name+'.cur')) or ('fleur' if name=='navigate' else 'crosshair'))
            except tk.TclError:c.configure(cursor='fleur' if name=='navigate' else 'crosshair')
    def mouse_press(e,i,force_pan=False):
        if busy or d is None or not boxes[i]:return
        if not force_pan and editmode.get()!='Navigate':
            recenter(e,i);return
        l,t,w,h,x,y,ww,hh=boxes[i]
        if not(l<=e.x<l+w and t<=e.y<t+h):return
        drag_state.clear();drag_state.update(i=i,x=e.x,y=e.y,cx=x+ww/2,cy=y+hh/2,sx=ww/w,sy=hh/h,ww=ww,hh=hh,moved=False)
        try:canv[i].configure(cursor='fleur')
        except tk.TclError:pass
    def mouse_drag(e,i):
        if busy or drag_state.get('i')!=i:return
        dx=e.x-drag_state['x'];dy=e.y-drag_state['y']
        if abs(dx)+abs(dy)>3:drag_state['moved']=True
        if not drag_state['moved']:return
        ww,hh=drag_state['ww'],drag_state['hh'];center[:]=[max(ww/2,min(1-ww/2,drag_state['cx']-dx*drag_state['sx'])),max(hh/2,min(1-hh/2,drag_state['cy']-dy*drag_state['sy']))];draw()
    def mouse_release(e,i,force_pan=False):
        if drag_state.get('i')!=i:return
        moved=drag_state['moved'];drag_state.clear();update_cursor()
        if not moved and not force_pan and editmode.get()=='Navigate':recenter(e,i)
    editmode.trace_add('write',update_cursor);update_cursor()
    def recenter(e,i):
        if busy or not d or not boxes[i]:return
        l,t,w,h,x,y,ww,hh=boxes[i]
        if not (l<=e.x<l+w and t<=e.y<t+h):return
        px=x+(e.x-l)/w*ww;py=y+(e.y-t)/h*hh
        if editmode.get()=='Navigate':center[:]=[px,py];draw();return
        s=settings();sig=signature(s)
        if preview_signature!=sig:status.set('Wait until preview is updated before editing.');return
        H,W=d['m'].shape; yy=min(H-1,int(py*H));xx=min(W-1,int(px*W));pt=[yy,xx]
        import copy
        ed=edits.entry_for_edit(current,*identity(pp[combo.current()]),d['auto_fingerprint'],len(d['auto_peaks']));prev=copy.deepcopy({'add':ed['add'],'remove':ed['remove']})
        existing=np.asarray([[g[3],g[2]] for g in d['results'][0][1]],dtype=int).reshape(-1,2);auto=set(map(tuple,d['auto_peaks']))
        if editmode.get()=='Add granule':
            if d['m'][yy,xx]==0 or int(d['m'][yy,xx]) not in {r[1] for r in d['results'][0][0]}:status.set('Click inside an included cell.');return
            if pt in ed['remove']:ed['remove'].remove(pt)
            elif tuple(pt) not in auto and pt not in ed['add']:ed['add'].append(pt)
        else:
            if not len(existing):return
            dist=np.sum((existing-[yy,xx])**2,axis=1);k=np.argmin(dist)
            if dist[k]>16:status.set('No maximum within 4 pixels. Zoom closer.');return
            pt=existing[k].tolist()
            if pt in ed['add']:ed['add'].remove(pt)
            elif pt not in ed['remove']:ed['remove'].append(pt)
        if {'add':ed['add'],'remove':ed['remove']}!=prev:edits.touch(ed);undo_stack.append((current,d['auto_fingerprint'],prev));refresh()

    def reset():
        for k,val in defaults.items():v[k].set(val)
        pix.set('');edge.set(False);split.set(False);split_method.set('Watershed');strict.set(False);peakedge.set(False);corrected_area.set(False);reject_shape.set(False);half_max.set(False);sigmin.set(.7);sigmax.set(2);circ.set(0);engine.set('Fiji native');v['prominence'].set(30);left.set('Original');right.set('Conservative');schedule()
    def experiment_dialog():
        if busy:return
        win=tk.Toplevel(root);win.title('Experiment Manager | XULAB');win.transient(root);win.grab_set()   # no fixed size: the window fits its text (V10, text was cut off)
        body=ttk.Frame(win,padding=18);body.pack(fill='both',expand=True)
        ttk.Label(body,text='Experiment Manager',style='Header.TLabel').pack(anchor='w')
        ttk.Label(body,text='One ID per biological experiment. Reuse it for all conditions from the same experiment. Wells and photos are read from filenames.',wraplength=520).pack(anchor='w',pady=8)
        vals={k:tk.StringVar(value=experiment.get(k,v)) for k,v in exp.DEFAULT.items()}
        for k,title in [('id','Experiment ID'),('name','Experiment name (optional)'),('passage','Cell passage (optional)'),('date','Acquisition date (YYYY-MM-DD, optional)')]:
            line=ttk.Frame(body);line.pack(fill='x',pady=3);ttk.Label(line,text=title,width=40).pack(side='left');ttk.Entry(line,textvariable=vals[k]).pack(side='right',fill='x',expand=True)
        advanced=ttk.LabelFrame(body,text='Statistics',padding=8);advanced.pack(fill='x',pady=10)
        for k,title,options in [('design','Design',['Matched','Independent']),('test','Method',['Nonparametric','Parametric']),('comparisons','Compare',['Control only','All pairs']),('plot_level','Plot dots',['Cells / images','Wells','Experiments']),('stars','Graph stars',['Lab Prism file (cells: mixed-effects + Dunnett)','Biological experiments (Tomadi tests)'])]:
            line=ttk.Frame(advanced);line.pack(fill='x',pady=3);ttk.Label(line,text=title).pack(side='left');ttk.Combobox(line,textvariable=vals[k],values=options,state='readonly',width=22).pack(side='right')
        reach_text=tk.StringVar();ttk.Label(body,textvariable=reach_text,wraplength=520,foreground='#C0762B').pack(anchor='w',pady=(0,6))
        def update_reach(*_):reach_text.set(exp.design_warning(sorted({c for c,_ in meta.values()}),{k:v.get() for k,v in vals.items()}))
        for k in ('design','test','comparisons'):vals[k].trace_add('write',update_reach)
        update_reach()
        ttk.Label(body,text='No p-values unless independent experiments are confirmed and at least three eligible experiments are available. Blank ID = descriptive results only (unless image overrides are supplied).',wraplength=520).pack(anchor='w')
        def save():
            new={k:v.get().strip() for k,v in vals.items()}
            try:
                if new['date']:datetime.date.fromisoformat(new['date'])
                if folder:(folder/'tomadi_experiment.json').write_text(json.dumps(new,indent=2),encoding='utf-8')
            except Exception as e:messagebox.showerror('Experiment',str(e),parent=win);return
            experiment.update(new);exp_label.set(new['id'] or 'Experiment not set');win.destroy()
        ttk.Button(body,text='Save experiment',style='Accent.TButton',command=save).pack(anchor='e',pady=12)
        win.update_idletasks();win.minsize(max(560,win.winfo_reqwidth()),win.winfo_reqheight())
    def merge_previous():
        nonlocal busy
        if busy:return
        paths=filedialog.askopenfilenames(title='Select Tomadi Experiment_data JSON archives (V7 to V10, Technical_data)',filetypes=[('Experiment data','Experiment_data_*.json'),('JSON','*.json')])
        if not paths:return
        paths=list(paths)
        while messagebox.askyesno('Add experiments',f'{len(paths)} archive(s) selected. Add archives from another results folder?'):
            extra=filedialog.askopenfilenames(title='Add experiment archives',filetypes=[('Experiment data','Experiment_data_*.json'),('JSON','*.json')])
            if not extra:break
            paths.extend(extra)
        target=filedialog.askdirectory(title='Destination for merged comparison')
        if not target:return
        warn=exp.merge_warning(paths,experiment)
        choice=messagebox.askyesnocancel('Confirm experimental design',f"Selected design: {experiment['design']} / {experiment['test']} / {experiment['comparisons']}.\n"+(warn+'\n\n' if warn else '')+"Are the distinct experiment IDs truly independent biological experiments?\nYes = enable eligible tests; No = descriptive only; Cancel = stop.")
        if choice is None:return
        snapshot=dict(experiment);busy=True;runbtn.config(state='disabled');status.set('Combining experiment archives…')
        def worker():
            try:q.put(('merged',exp.merge(paths,target,snapshot,choice)))
            except Exception:q.put(('error',traceback.format_exc()))
        threading.Thread(target=worker,daemon=True).start();root.after(100,poll)
    def start_batch():
        nonlocal busy
        if busy or not pp:return
        store_current();blocked=sg_conditions.blocking(detections)
        if blocked:   # V10: no batch while an image has no condition chosen (conflict, ambiguous or unknown name)
            messagebox.showwarning('Conditions to check',f'{len(blocked)} image(s) have no recognised condition, e.g.\n'+'\n'.join(f'{k}: {detections[k].note}' for k in blocked[:6])+'\n\nChoose their condition in the Conditions table (orange rows).');conditions_dialog();return
        try:s=settings()
        except Exception as e:messagebox.showerror('Settings',str(e));return
        if d is None or preview_signature!=signature(s):messagebox.showerror('Preview required','Wait for a successful preview with the selected settings.');return
        # Same check as the batch, on a copy: list every image whose corrections will not be applied, with the reason.
        report=[]
        if edits.has_any():
            status.set('Checking manual corrections…');root.update_idletasks()
            report=inactive_corrections(folder,pp,s,edits,loader=lambda p,s_:cache[(p,s_.channel,s_.pixel_um)] if (p,s_.channel,s_.pixel_um) in cache else load(p,s_),identity=identity)
            status.set('')
        if report and not messagebox.askyesno('Inactive corrections',f'{len(report)} image(s) have corrections that will NOT be applied:\n\n'+'\n'.join(report[:15])+('\n…' if len(report)>15 else '')+'\n\nOpen an image and use "Reapply valid points" to carry its corrections over. Continue without them?'):return
        store_current();f=filedialog.askdirectory(title='Output folder')
        if not f:return
        group_counts=condition_counts(meta)
        method=method_var.get()
        hints=stress_hints(folder,pp)
        if len(hints)>1:
            messagebox.showwarning('Mixed stress methods','Both Heat Shock and arsenite appear in the file paths. Please analyze them in separate runs to avoid mixing controls.');return
        if hints and method!='Not specified' and method not in hints:
            if not messagebox.askyesno('Stress method','The selected stress method differs from the file names. Continue with the selected label?'):return
        group_text=', '.join(f'{c}: {n} image(s)' for c,n in sorted(group_counts.items()))
        if not messagebox.askyesno('Confirm',f'Analyze {len(pp)} images with shared settings?\nConditions: {group_text}\nStress induction: {method}\nMode: '+(s.split_method+' (surfaces estimated)' if s.split else 'Conservative')+'\nResults are provisional.'+('\n\n'+w_ if (w_:=exp.design_warning(sorted(group_counts),experiment,experiment_count(meta,experiment))) and independent.get() else '')):return
        rid=run_id(method);qc_choice=qc_mode.get();outputs_snapshot=out_choice[0];exp_snapshot=dict(experiment);out=Path(f)/('SG_V10_'+rid);busy=True;runbtn.config(state='disabled');status.set('Analysis running…');data=(folder,list(pp),out,s,dict(meta),list(log),independent.get(),edits.copy())
        def worker():
            try:r=batch(*data,progress=lambda x:q.put(('progress',x)),method=method,runid=rid,qc_mode=qc_choice,experiment=exp_snapshot,outputs=outputs_snapshot);q.put(('done',(out,r)))
            except Exception:q.put(('error',traceback.format_exc()))
        threading.Thread(target=worker,daemon=True).start();root.after(100,poll)
    def poll():
        nonlocal busy,last_output
        try:
            while True:
                kind,val=q.get_nowait()
                if kind=='progress':status.set(val)
                else:
                    busy=False;runbtn.config(state='normal')
                    if kind=='done':
                        out,(n,c,e)=val;last_output=out;status.set(f'Complete: {out}');reports=[p for p in out.glob('*.xlsx') if not p.name.startswith('Global_Comparison_')];opened=messagebox.askyesno('Results',f'{n} cells, {c} maxima, {e} failed image(s).\n{len(reports)} condition workbook(s).\n{out}\nOpen '+('the condition workbook?' if len(reports)==1 else 'the results folder?'))
                        if opened:
                            try:
                                target=reports[0] if len(reports)==1 else out
                                if os.name=='nt':os.startfile(str(target))
                                else:messagebox.showinfo('Report path',str(target))
                            except OSError as exc:messagebox.showwarning('Open report',str(exc))
                    elif kind=='cellpose':
                        import sg_cellpose
                        new,only,rec=val;status.set('Cellpose finished.');messagebox.showinfo('Cellpose',sg_cellpose.summary(rec))
                        open_folder(new,only);return
                    elif kind=='merged':
                        last_output=val;status.set(f'Merged results: {val}');messagebox.showinfo('Merged results',str(val))
                        if os.name=='nt':os.startfile(str(val))
                    else:status.set('Batch failed');messagebox.showerror('Error',val)
                    change_image();return
        except queue.Empty:root.after(120,poll)
    for k in ('prominence','threshold','min_pixels','count_min','channel','bg_radius','local_min','max_pixels'):v[k].trace_add('write',schedule)
    for vr in (edge,pix,engine,fiji_dir,strict,peakedge,sigmin,sigmax,circ,corrected_area,reject_shape,half_max):vr.trace_add('write',schedule)
    split_method.trace_add('write',lambda *_:right.set(split_method.get()) if split.get() else None)
    for vr in (v['zoom'],v['bright'],contours,points,left,right):vr.trace_add('write',schedule_draw)
    def close_app():
        if busy:messagebox.showwarning('Analysis running','Wait for the batch to finish before closing.');return
        if edits.has_any() and not messagebox.askyesno('Close','Close the application? Unsaved manual corrections will be lost.'):return
        root.destroy()
    def open_last(prism=False):
        if last_output is None:messagebox.showinfo('Results','Run an analysis first.');return
        target=next((last_output/'Prism').glob('*.pzfx'),last_output/'Prism') if prism else last_output
        try:
            if os.name=='nt':os.startfile(str(target))
            else:messagebox.showinfo('File path',str(target))
        except OSError as exc:messagebox.showwarning('Open file',f'{exc}\nOpen manually: {target}')
    menus=tk.Menu(root);file_menu=tk.Menu(menus,tearoff=0);file_menu.add_command(label='Open dataset…',command=open_folder);file_menu.add_command(label='Open several folders…',command=open_folders);file_menu.add_command(label='Save metadata',command=save_meta);file_menu.add_command(label='Save corrections',command=save_edits);file_menu.add_command(label='Save settings as preset…',command=save_preset);file_menu.add_separator();file_menu.add_command(label='Run batch analysis…',command=start_batch);file_menu.add_command(label='Open last results folder',command=open_last);file_menu.add_command(label='Open last Prism data project',command=lambda:open_last(True));file_menu.add_command(label='Exit',command=close_app);menus.add_cascade(label='File',menu=file_menu);exp_menu=tk.Menu(menus,tearoff=0);exp_menu.add_command(label='Experiment Manager…',command=experiment_dialog);exp_menu.add_command(label='Merge previous experiments…',command=merge_previous);menus.add_cascade(label='Experiment',menu=exp_menu)
    analysis_menu=tk.Menu(menus,tearoff=0);analysis_menu.add_command(label='Fiji reference settings',command=fiji_reference);analysis_menu.add_command(label='Connect Fiji…',command=connect_fiji);analysis_menu.add_command(label='Maxima audit…',command=show_audit);analysis_menu.add_command(label='Calibration assistant…',command=lambda:calibration_assistant());analysis_menu.add_command(label='Segment cells with Cellpose…',command=lambda:segment_cells());analysis_menu.add_separator();analysis_menu.add_command(label='Reset settings',command=reset);menus.add_cascade(label='Analysis',menu=analysis_menu)
    view_menu=tk.Menu(menus,tearoff=0);view_menu.add_command(label='Original / Raw maxima',command=lambda:(left.set('Original'),right.set('Raw maxima')));view_menu.add_command(label='Original / Threshold',command=lambda:(left.set('Original'),right.set('Threshold')));view_menu.add_command(label='Watershed / Progressive split',command=lambda:(left.set('Watershed'),right.set('Progressive split')));view_menu.add_checkbutton(label='Show granule centers',variable=points);view_menu.add_checkbutton(label='Show Cellpose outlines',variable=contours);menus.add_cascade(label='View',menu=view_menu)
    help_menu=tk.Menu(menus,tearoff=0);help_menu.add_command(label='User guide',command=lambda:os.startfile(str(assets/'README.txt')) if os.name=='nt' else messagebox.showinfo('User guide',str(assets/'README.txt')));help_menu.add_command(label='About',command=lambda:messagebox.showinfo('About','SG Analyser Tomadi V10 | XULAB\nFiji reference + optional experimental split and half-max area. Research prototype.'));menus.add_cascade(label='Help',menu=help_menu);root.config(menu=menus)
    apply_display()
    # V10 hover help: loading ring, then the explanation. Delay chosen in Help > Hover help, saved in the user config.
    import sg_tooltips
    tip_delay=tk.IntVar(value=load_cfg().get('tooltip_delay_ms',3000))
    tip_delay.trace_add('write',lambda *_:save_cfg(tooltip_delay_ms=tip_delay.get()))
    hover_menu=tk.Menu(help_menu,tearoff=0)
    for label,ms in (('After 3 s',3000),('After 1.5 s',1500),('Off',0)):hover_menu.add_radiobutton(label=label,variable=tip_delay,value=ms)
    help_menu.insert_cascade(0,label='Hover help',menu=hover_menu)
    hover,_=sg_tooltips.install(root,theme,tip_delay.get,{combo:'Choose the image shown in both panels.',cond_btn:sg_tooltips.TIPS['Conditions…'],outputs_btn:sg_tooltips.TIPS['Outputs'],edit_box:sg_tooltips.TIPS['Edit mode'],**{b:sg_tooltips.TIPS['View'] for b in view_boxes}})
    root.protocol('WM_DELETE_WINDOW',close_app);root.after(150,open_folder);root.mainloop()

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--input',type=Path);parser.add_argument('--output',type=Path);parser.add_argument('--split',action='store_true');parser.add_argument('--split-method',choices=['Watershed','Progressive split',PROG2,HALF_MAX],default='Watershed');parser.add_argument('--prominence',type=int,default=None);parser.add_argument('--engine',choices=['Fiji native','Local multiscale','Legacy Python']);parser.add_argument('--threshold',type=int,default=45);parser.add_argument('--method',choices=['Not specified','Heat Shock','Sodium arsenite (As)'],default='Not specified');parser.add_argument('--trusted-cellpose',action='store_true');args=parser.parse_args()
    if args.input:
        if not args.output or not args.trusted_cellpose:parser.error('--output and --trusted-cellpose required')
        import sys,sg_cli;sys.exit(sg_cli.legacy(args))     # same checks as the interface (corrections, experiment file); V7 run-folder layout
    else:gui()
