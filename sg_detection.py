"""Detection engines. Native ImageJ uses the user's local ij.jar, never silently falls back."""
from pathlib import Path
import shutil, subprocess, tempfile, hashlib, os, re
from functools import lru_cache
import numpy as np
from scipy import ndimage as ndi
from skimage.morphology import h_maxima
from skimage.measure import perimeter_crofton
STRUCT=np.ones((3,3),bool)

def find_fiji(folder):
    if not folder:raise ValueError('Connect your Fiji installation using Detect → Connect Fiji installation.')
    p=Path(folder)
    if not p.is_dir():raise ValueError('Select the Fiji installation directory (Fiji.app).')
    jars=list((p/'jars').glob('ij-*.jar')) if (p/'jars').is_dir() else []
    jars=[j for j in jars if re.fullmatch(r'ij-\d[^/]*\.jar',j.name)]
    if (p/'ij.jar').is_file():jars.append(p/'ij.jar')
    if len(jars)!=1:raise ValueError('Expected exactly one ImageJ ij.jar / ij-<version>.jar in Fiji. Found: '+str([x.name for x in jars]))
    java=[]
    for sub in ('java','jre','jdk'):
        q=p/sub
        if q.is_dir():java+=list(q.rglob('java.exe' if os.name=='nt' else 'java'))
    java=[j for j in java if j.parent.name=='bin' and j.is_file()]
    exe=str(sorted(java)[0]) if java else shutil.which('java')
    if not exe:raise ValueError('Java runtime not found in Fiji or PATH. Select a Fiji installation including Java.')
    return exe,str(jars[0])

@lru_cache(maxsize=32)
def native_cached(raw,shape,prom,strict,edge,exe,jar,mtime):
    with tempfile.TemporaryDirectory(prefix='tom_hadi_') as tmp:
        src=Path(tmp)/'signal.raw'; dst=Path(tmp)/'maxima.csv';src.write_bytes(raw)
        cp=os.pathsep.join([str(Path(__file__).resolve().parent),jar])
        cmd=[exe,'-Djava.awt.headless=true','-cp',cp,'NativeMaxima',str(src),str(shape[1]),str(shape[0]),str(prom),str(strict).lower(),str(edge).lower(),str(dst)]
        r=subprocess.run(cmd,capture_output=True,text=True,timeout=40,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if r.returncode or not dst.exists():raise RuntimeError('Native Fiji failed: '+(r.stderr or r.stdout)[-1500:])
        return tuple(tuple(map(int,line.split(','))) for line in dst.read_text().splitlines() if line.strip())

def plateaus(a,h):
    if h<=0:raise ValueError('Prominence must be positive')
    labs,n=ndi.label(h_maxima(a,h),STRUCT); coords=[]
    for i,sl in enumerate(ndi.find_objects(labs),1):
        yy,xx=np.where(labs[sl]==i); yy+=sl[0].start;xx+=sl[1].start
        z=a[yy,xx];keep=z==z.max();yy=yy[keep];xx=xx[keep]
        k=np.argmin((yy-yy.mean())**2+(xx-xx.mean())**2);coords.append((yy[k],xx[k]))
    return np.asarray(coords,dtype=int).reshape(-1,2)

def signals(a,s):
    raw=a.astype(np.float32)
    # Grayscale opening with a disk: morphological background estimate, not Fiji Rolling Ball.
    if s.bg_radius>0:
        r=s.bg_radius; yy,xx=np.ogrid[-r:r+1,-r:r+1]; bg=ndi.grey_opening(raw,footprint=(xx*xx+yy*yy<=r*r))
    else:bg=np.zeros_like(raw)
    corrected=np.maximum(raw-bg,0)
    response=np.zeros_like(raw)
    for scale in sorted({s.sigma_min,(s.sigma_min+s.sigma_max)/2,s.sigma_max}):
        dog=ndi.gaussian_filter(corrected,scale)-ndi.gaussian_filter(corrected,scale*1.8)
        response=np.maximum(response,dog)
    return corrected,response

def detect(a,s,corrected,response,return_raw=False):
    if s.engine=='Fiji native':
        exe,jar=find_fiji(s.fiji_dir)
        peaks=np.asarray(native_cached(a.tobytes(),a.shape,s.prominence,s.strict,s.exclude_edge_maxima,exe,jar,Path(jar).stat().st_mtime),dtype=int).reshape(-1,2)
    else:
        target=response if s.engine=='Local multiscale' else a
        peaks=plateaus(target,s.prominence)
        if s.exclude_edge_maxima and len(peaks):peaks=peaks[(peaks[:,0]>0)&(peaks[:,0]<a.shape[0]-1)&(peaks[:,1]>0)&(peaks[:,1]<a.shape[1]-1)]
    raw_peaks=peaks.copy()
    if len(peaks):
        y,x=peaks.T; keep=(a[y,x]>=s.count_min)&(corrected[y,x]>=s.local_min)
        peaks=peaks[keep]
    return (peaks,raw_peaks) if return_raw else peaks

def circularity(mask):
    p=perimeter_crofton(mask,directions=4)
    return min(1.,4*np.pi*mask.sum()/p**2) if p else 0.
