"""SG Analyzer v0.1: Fiji maxima + Python measurements. Trusted Cellpose files only."""
from pathlib import Path
import argparse, csv, json, math, statistics as st, datetime, re
import numpy as np
import sg_report
import tifffile as tif
from scipy import ndimage as ndi
from skimage.morphology import h_maxima
from PIL import Image, ImageDraw

HEAD = ['Image','Cell ID','SG Count','SG Positive','Cell Used For Size','SGs Measured For Size','SGs Not Measured','Mean SG Area (µm²)']
GHEAD = ['Image','Cell ID','X (px)','Y (px)','Peak intensity','Area (µm²)','Status']
STRUCT = np.ones((3,3), bool)

def pairs(folder):
    found=[]
    for mask in sorted(folder.rglob('*_seg.npy')):
        stem=mask.name[:-8]
        ims=[p for p in mask.parent.iterdir() if p.is_file() and p.stem==stem and p.suffix.lower() in ('.tif','.tiff')]
        if len(ims)!=1: raise ValueError(f'{mask.name}: expected exactly one matching TIFF, got {len(ims)}')
        found.append((ims[0],mask))
    if not found: raise ValueError('No TIFF / _seg.npy pairs in the selected folder.')
    unmatched=[p.relative_to(folder).as_posix() for p in folder.rglob('*') if p.is_file() and p.suffix.lower() in ('.tif','.tiff') and p not in [a for a,b in found]]
    if unmatched: print('Unmatched TIFF files (not analyzed):', ', '.join(unmatched))
    return found,unmatched

def load(im,mp,channel,override=None):
    with tif.TiffFile(im) as f:
        a=f.asarray(); ax=f.series[0].axes
        if ax=='CYX':
            if not 1<=channel<=a.shape[0]: raise ValueError(f'{im.name}: channel absent')
            a=a[channel-1]
        elif ax=='YX':
            if channel!=1: raise ValueError(f'{im.name}: single channel; select 1')
        else: raise ValueError(f'{im.name}: unsupported axes {ax}; supply 2D MAX CYX/YX TIFF')
        if a.dtype!=np.uint8: raise ValueError(f'{im.name}: expected 8-bit data; no automatic rescaling')
        if override is not None: sx=sy=float(override)
        else:
            unit=str((f.imagej_metadata or {}).get('unit','')).lower()
            if unit not in ('micron','um','µm','μm','micrometer','micrometre','microns'): raise ValueError(f'{im.name}: calibration missing; provide pixel size in µm')
            xr=f.pages[0].tags['XResolution'].value; yr=f.pages[0].tags['YResolution'].value
            sx=xr[1]/xr[0]; sy=yr[1]/yr[0]
    # Cellpose's dictionary is pickled: never load unknown/untrusted files.
    d=np.load(mp,allow_pickle=True).item(); m=np.asarray(d['masks'])
    if m.shape!=a.shape or m.ndim!=2 or m.dtype.kind not in 'ui' or np.any(m<0): raise ValueError(f'{mp.name}: invalid mask dimensions/labels')
    if not np.any(m): raise ValueError(f'{mp.name}: no cells')
    if not (math.isfinite(sx) and math.isfinite(sy) and sx>0 and sy>0): raise ValueError('Invalid calibration')
    return a,m,sx,sy

def preview_maxima(a,prom):
    # Approximation only: h-maxima is NOT Fiji MaximumFinder. One representative per plateau.
    labs,n=ndi.label(h_maxima(a,prom),STRUCT); coords=[]
    for i,sl in enumerate(ndi.find_objects(labs),1):
        yy,xx=np.where(labs[sl]==i); yy=yy+sl[0].start; xx=xx+sl[1].start
        v=a[yy,xx]; keep=v==v.max(); yy,xx=yy[keep],xx[keep]
        k=np.argmin((yy-yy.mean())**2+(xx-xx.mean())**2); coords.append((int(yy[k]),int(xx[k])))
    return np.array(coords,dtype=int).reshape(-1,2)

def prepare_fiji(items,out,prom):
    work=out/'Fiji_work'; work.mkdir(); commands=['setBatchMode(true);']
    def q(p): return str(p.resolve()).replace('\\','/').replace('"','\\"')
    for i,(im,mp,a,m,sx,sy) in enumerate(items):
        src=work/f'{i:04d}_signal.tif'; dst=work/f'{i:04d}_maxima.tif'; tif.imwrite(src,a)
        commands += [f'open("{q(src)}");', 'original = getImageID();',f'run("Find Maxima...", "prominence={prom} output=[Single Points]");',f'saveAs("Tiff", "{q(dst)}");','close();','selectImage(original);','close();']
    commands+=['setBatchMode(false);','print("SG Analyzer: maxima saved.");']
    macro=work/'Detect_Maxima.ijm'; macro.write_text('\n'.join(commands),encoding='utf-8'); return macro

def analyze(a,m,peaks,sx,sy,threshold,min_pixels,exclude_edge,name):
    ids=np.unique(m); ids=ids[ids>0]; edgeids=set(np.concatenate([m[0],m[-1],m[:,0],m[:,-1]]).tolist())-{0}
    accepted=set(map(int,ids))-(edgeids if exclude_edge else set()); by={i:[] for i in sorted(accepted)}
    labels,n=ndi.label(a>=threshold,STRUCT); areas=np.bincount(labels.ravel(),minlength=n+1)
    peakcounts=np.bincount(labels[peaks[:,0],peaks[:,1]],minlength=n+1) if len(peaks) else np.zeros(n+1,int)
    # component must belong entirely to one cell and not touch image border
    minlab=np.full(n+1,np.iinfo(np.int64).max,dtype=np.int64); maxlab=np.zeros(n+1,dtype=np.int64)
    np.minimum.at(minlab,labels.ravel(),m.ravel()); np.maximum.at(maxlab,labels.ravel(),m.ravel())
    edgecomps=set(np.concatenate([labels[0],labels[-1],labels[:,0],labels[:,-1]]).tolist())
    allg=[]; measured=set(); outside=0
    for y,x in peaks:
        cell=int(m[y,x]); comp=int(labels[y,x]); area=None
        if cell not in accepted:
            outside+=1; continue
        if comp==0: status='Below size threshold'
        elif peakcounts[comp]!=1: status='Multiple maxima in component'
        elif minlab[comp]!=cell or maxlab[comp]!=cell: status='Component crosses cell boundary'
        elif comp in edgecomps: status='Component touches image edge'
        elif areas[comp]<min_pixels: status='Below minimum area'
        else: status='Measured'; area=float(areas[comp]*sx*sy); measured.add(comp)
        g=[name,cell,int(x),int(y),int(a[y,x]),area,status]; allg.append(g); by[cell].append(g)
    rows=[]
    for cell,gs in by.items():
        ar=[g[5] for g in gs if g[5] is not None]; n=len(gs); k=len(ar)
        rows.append([name,cell,n,int(n>0),int(k>0),k,n-k,float(np.mean(ar)) if k else None])
    rgb=np.repeat(a[:,:,None],3,axis=2); contour=np.zeros(m.shape,bool)
    contour[1:] |= (m[1:]!=m[:-1])&(m[1:]>0); contour[:-1] |= (m[:-1]!=m[1:])&(m[:-1]>0)
    contour[:,1:] |= (m[:,1:]!=m[:,:-1])&(m[:,1:]>0); contour[:,:-1] |= (m[:,:-1]!=m[:,1:])&(m[:,:-1]>0)
    rgb[contour]=[0,170,255]; eligible=np.isin(labels,list(measured)) & (labels>0)
    rgb[eligible]=np.maximum(rgb[eligible],np.array([0,105,0],np.uint8)); rgb[eligible,1]=255
    img=Image.fromarray(rgb).resize((a.shape[1]*2,a.shape[0]*2),Image.Resampling.NEAREST); draw=ImageDraw.Draw(img)
    for g in allg:
        x,y=g[2]*2,g[3]*2; color='#00ff66' if g[5] is not None else '#ff9c36'; draw.ellipse((x-3,y-3,x+3,y+3),outline=color,width=1)
    for cell in by:
        ys,xs=np.where(m==cell); k=np.argmin((ys-ys.mean())**2+(xs-xs.mean())**2); draw.text((int(xs[k])*2,int(ys[k])*2),str(cell),fill='white',stroke_width=1,stroke_fill='black')
    return rows,allg,img,dict(cells=len(rows),detected=len(peaks),ignored_peaks=outside,edge_cells=len(edgeids),pixel_x_um=sx,pixel_y_um=sy,signal_min=int(a.min()),signal_max=int(a.max()))

def write_csv(path,head,rows):
    with path.open('w',newline='',encoding='utf-8-sig') as f: w=csv.writer(f); w.writerow(head); w.writerows(rows)

def metrics(rows):
    counts=[r[2] for r in rows]; pos=[c for c in counts if c>0]; size=[r[7] for r in rows if r[7] is not None]; n=len(rows); p=len(pos); k=len(size); total=sum(counts); measured=sum(r[5] for r in rows); notm=total-measured
    div=lambda a,b:a/b if b else None
    mean=lambda a:st.mean(a) if a else None
    sd=lambda a:st.stdev(a) if len(a)>1 else None
    sem=lambda a:sd(a)/math.sqrt(len(a)) if len(a)>1 else None
    return [n,p,n-p,div(p,n),div(n-p,n),k,n-k,div(k,n),total,mean(counts),sd(counts),sem(counts),min(counts,default=None),max(counts,default=None),mean(pos),sd(pos),sem(pos),measured,notm,div(measured,total),div(notm,total),mean(size),sd(size),sem(size),min(size,default=None),max(size,default=None),div(measured,k),div(notm,n),div(k,p)]

LABELS=['Total cells analyzed','SG-positive cells','SG-negative cells','SG-positive cells (%)','SG-negative cells (%)','Cells used for size','Cells not used for size','Cells used for size (%)','Total SG count','Mean SGs per cell','SD SG count (cells)','SEM SG count (cells)','Minimum SG count','Maximum SG count','Mean SGs per SG-positive cell','SD SGs among positive cells','SEM SGs among positive cells','Total SGs measured for size','Total SGs NOT measured','SGs measured (%)','SGs not measured (%)','Mean SG area per size-eligible cell (µm²)','SD of per-cell mean SG area (µm²)','SEM of per-cell mean SG area (µm²)','Minimum per-cell mean SG area (µm²)','Maximum per-cell mean SG area (µm²)','Mean measured SGs per eligible cell','Mean unmeasured SGs per cell','Fraction of SG-positive cells with size data (%)']
PERCENT={3,4,7,19,20,28}; INTEGER={0,1,2,5,6,8,12,13,17,18}

def formulas(n):
    # Summary B2:B30, data row 2 onward; blank size values excluded.
    end=max(2,n+1); C=f"Cells!C2:C{end}"; D=f"Cells!D2:D{end}"; E=f"Cells!E2:E{end}"; F=f"Cells!F2:F{end}"; G=f"Cells!G2:G{end}"; H=f"Cells!H2:H{end}"
    return [f'=COUNT(Cells!B2:B{end})',f'=SUM({D})','=B2-B3','=IFERROR(B3/B2,"")','=IFERROR(B4/B2,"")',f'=SUM({E})','=B2-B7','=IFERROR(B7/B2,"")',f'=SUM({C})','=IFERROR(B10/B2,"")',f'=IF(B2<2,"",STDEV({C}))','=IF(B2<2,"",B12/SQRT(B2))',f'=IF(B2=0,"",MIN({C}))',f'=IF(B2=0,"",MAX({C}))','=IFERROR(B10/B3,"")',f'=IF(B3<2,"",SQRT(MAX(0,(SUMSQ({C})-B10^2/B3)/(B3-1))))','=IF(B3<2,"",B17/SQRT(B3))',f'=SUM({F})',f'=SUM({G})','=IFERROR(B19/B10,"")','=IFERROR(B20/B10,"")',f'=IF(B7=0,"",AVERAGE({H}))',f'=IF(B7<2,"",STDEV({H}))','=IF(B7<2,"",B24/SQRT(B7))',f'=IF(B7=0,"",MIN({H}))',f'=IF(B7=0,"",MAX({H}))','=IFERROR(B19/B7,"")','=IFERROR(B20/B2,"")','=IFERROR(B7/B3,"")']

def export_excel(path,rows,granules,settings,meta,names,by,statsrows,reprows):
    # Runtime dependency for user's local program (no Excel installation needed).
    import xlsxwriter
    with xlsxwriter.Workbook(str(path)) as w:
        hdr=w.add_format({'bold':True,'bg_color':'#087D74','font_color':'white','text_wrap':True,'valign':'vcenter'}); dec=w.add_format({'num_format':'0.000'}); pct=w.add_format({'num_format':'0.0%'}); integer=w.add_format({'num_format':'0'})
        for name,heads,data,widths in [('Cells',HEAD+['Condition','Replicate'],[r+list(meta[r[0]]) for r in rows],[36,12,12,12,17,19,19,20,20,20]),('Granules',GHEAD+['Condition','Replicate'],[r+list(meta[r[0]]) for r in granules],[36,12,12,12,16,16,42,20,20]),('Stats',['Endpoint','Test','Group 1','Group 2','p raw','p adjusted','Significance','Note'],statsrows,[25,23,20,20,14,14,15,85]),('Replicates',['Endpoint','Condition','Replicate','Eligible cells','Value'],reprows,[25,20,20,18,18]),('Settings',['Parameter','Value'],[[k,str(v)] for k,v in settings.items()],[32,95])]:
            s=w.add_worksheet(name); s.freeze_panes(1,0); s.set_row(0,32); s.write_row(0,0,heads,hdr)
            for i,width in enumerate(widths):s.set_column(i,i,width)
            for j,row in enumerate(data,1):
                for i,v in enumerate(row):
                    if v is not None: s.write(j,i,v,dec if isinstance(v,float) else None)
            if data:s.autofilter(0,0,len(data),len(heads)-1)
        s=w.add_worksheet('Summary'); s.set_column(0,0,53); s.set_column(1,1,22); s.set_row(0,28); s.write_row(0,0,['Measurement','All cells'],hdr); s.freeze_panes(1,0)
        for i,(label,form,val) in enumerate(zip(LABELS,formulas(len(rows)),metrics(rows))):
            s.write(i+1,0,label); s.write_formula(i+1,1,form,pct if i in PERCENT else integer if i in INTEGER else dec,'' if val is None else val)
        from xlsxwriter.utility import xl_col_to_name
        start=2
        for j,c in enumerate(names,2):
            rr=by[c]; end=start+len(rr)-1; letter=xl_col_to_name(j); s.set_column(j,j,22);s.write(0,j,c,hdr)
            if not rr: continue
            for i,(form,val) in enumerate(zip(formulas(len(rows)),metrics(rr))):
                form=re.sub(r'Cells!([B-H])2:[B-H]\d+',lambda m:f'Cells!{m[1]}{start}:{m[1]}{end}',form)
                form=re.sub(r'(?<![!A-Z0-9:])B(\d+)',lambda m:letter+m[1],form)
                s.write_formula(i+1,j,form,pct if i in PERCENT else integer if i in INTEGER else dec,'' if val is None else val)
            start=end+1

def run(folder,out,channel=2,prom=30,threshold=45,min_pixels=1,exclude_edge=False,override=None,engine='fiji',confirm=None,excel=True,independent=False):
    if not (1<=prom<=255 and 1<=threshold<=255 and min_pixels>=1): raise ValueError('Prominence/threshold: 1–255; minimum area: >=1 pixel')
    pp,unmatched=pairs(folder); meta=sg_report.mapping(folder,[im.relative_to(folder).as_posix() for im,mp in pp]); items=[(im,mp,*load(im,mp,channel,override)) for im,mp in pp]; out.mkdir(parents=True,exist_ok=False)
    settings={'Version':'2.0 PROVISIONAL – protocol not provided','Engine':engine,'Channel (1-based)':channel,'Prominence':prom,'Size threshold (inclusive)':threshold,'Min area pixels':min_pixels,'Exclude edge cells':exclude_edge,'Connectivity':8,'Count rule':'All maxima inside included masks; no minimum absolute intensity for count','Size rule':'One maximum globally per 8-connected threshold component; entire component inside cell; no image edge','Unmatched TIFF (ignored)':'; '.join(unmatched),'Pixel sizes':'Per-image metadata or manual override; see QC.csv','SD/SEM':'Summary: descriptive per-cell statistics. Graphs: see figure notes.','Independent replicates confirmed':independent}
    if engine=='fiji':
        macro=prepare_fiji(items,out,prom)
        if confirm is None: input(f'Open {macro} in Fiji, Run, then press Enter here: ')
        else: confirm(macro)
    allrows=[]; allg=[]; qc=[]; (out/'Control_images').mkdir()
    for i,(im,mp,a,m,sx,sy) in enumerate(items):
        if engine=='fiji':
            f=out/'Fiji_work'/f'{i:04d}_maxima.tif'
            if not f.exists():raise ValueError(f'Fiji output missing: {f.name}. Run the macro completely.')
            v=tif.imread(f)
            if v.shape!=a.shape or not np.isin(v,[0,255]).all(): raise ValueError(f'Unexpected Fiji maxima image: {f.name}')
            # ImageJ Single Points output: sparse white maxima on black (raw pixels, not LUT).
            if np.count_nonzero(v)>v.size//2:raise ValueError('Unexpected inverted maxima image; check Fiji output.')
            peaks=np.argwhere(v==255)
        else:peaks=preview_maxima(a,prom)
        rows,gs,img,info=analyze(a,m,peaks,sx,sy,threshold,min_pixels,exclude_edge,im.relative_to(folder).as_posix())
        allrows+=rows;allg+=gs;qc.append({'Image':im.relative_to(folder).as_posix(),**info});img.save(out/'Control_images'/f'{i:04d}_{im.stem}_QC.png');print(im.name,len(rows),'cells',sum(r[2] for r in rows),'maxima counted')
    names=sg_report.order(meta)
    allrows.sort(key=lambda r:(names.index(meta[r[0]][0]),r[0],r[1]))
    names,by,statsrows,reprows=sg_report.report(out,allrows,meta,independent)
    write_csv(out/'Cells.csv',HEAD+['Condition','Replicate'],[r+list(meta[r[0]]) for r in allrows]);write_csv(out/'Granules.csv',GHEAD+['Condition','Replicate'],[r+list(meta[r[0]]) for r in allg]);write_csv(out/'Summary.csv',['Measurement','All cells']+names,[[label,metrics(allrows)[i]]+[metrics(by[c])[i] for c in names] for i,label in enumerate(LABELS)]);write_csv(out/'Stats.csv',['Endpoint','Test','Group 1','Group 2','p raw','p adjusted','Significance','Note'],statsrows);write_csv(out/'Replicates.csv',['Endpoint','Condition','Replicate','Eligible cells','Value'],reprows);write_csv(out/'QC.csv',list(qc[0]),[list(x.values()) for x in qc]);(out/'Settings.json').write_text(json.dumps(settings,indent=2,ensure_ascii=False),encoding='utf-8')
    if excel:export_excel(out/'Stress_Granule_Analysis.xlsx',allrows,allg,settings,meta,names,by,statsrows,reprows)
    return allrows,allg,settings

def gui():
    import tkinter as tk
    from tkinter import filedialog,messagebox, simpledialog
    root=tk.Tk();root.withdraw(); messagebox.showinfo('SG Analyzer V2','Choisis un dossier contenant les TIFF MAX et les fichiers _seg.npy correspondants (Cellpose de confiance uniquement).')
    folder=filedialog.askdirectory(title='Dossier des images TIFF et masques Cellpose');
    if not folder:return
    outbase=filedialog.askdirectory(title='Dossier où enregistrer les résultats');
    if not outbase:return
    def askint(title,prompt,initial,lo,hi):
        v=simpledialog.askinteger(title,prompt,initialvalue=initial,minvalue=lo,maxvalue=hi,parent=root)
        if v is None:raise InterruptedError()
        return v
    try:
        channel=askint('Canal','Canal G3BP1 (1 ou 2) ?',2,1,99);prom=askint('Maxima','Prominence (8 bits)',30,1,255);threshold=askint('Threshold','Seuil pour la surface (8 bits)',45,1,255); minpix=askint('Surface','Nombre minimum de pixels (1 = aucun filtre supplémentaire)',1,1,100000)
        edge=messagebox.askyesno('Bords','Exclure les cellules touchant les bords de l’image ? (Non = conserver)');engine='fiji' if messagebox.askyesno('Moteur','Utiliser Fiji Find Maxima ?\nOui : Fiji (recommandé).\nNon : aperçu Python approximatif (non équivalent).') else 'preview'
        over=None
        if messagebox.askyesno('Calibration','Forcer une taille de pixel (µm) ?\nNon : lire les métadonnées TIFF.'):
            over=simpledialog.askfloat('Calibration','µm par pixel',minvalue=0.000001,parent=root)
            if over is None:raise InterruptedError()
        def confirm(macro):
            root.clipboard_clear();root.clipboard_append(str(macro));root.update()
            if not messagebox.askokcancel('Étape Fiji',f'Ouvre Fiji, puis Plugins > Macros > Run... et sélectionne :\n{macro}\n\nChemin copié dans le presse-papiers. Attends la fin dans Fiji, puis clique OK ici.'):raise InterruptedError()
        independent=False
        if (Path(folder)/'conditions.csv').exists():
            independent=messagebox.askyesno('Statistiques','Les identifiants Replicate du CSV désignent-ils des répétitions biologiques indépendantes, non appariées, et non de simples images ou cellules ? Oui uniquement si confirmé.')
        out=Path(outbase)/('SG_'+datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f'));run(Path(folder),out,channel,prom,threshold,minpix,edge,over,engine,confirm,independent=independent);messagebox.showinfo('Analyse terminée',f'Résultats :\n{out}')
    except InterruptedError:pass
    except Exception as e:messagebox.showerror('Erreur',str(e));raise
    finally:root.destroy()

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--input',type=Path);p.add_argument('--output',type=Path);p.add_argument('--channel',type=int,default=2);p.add_argument('--prominence',type=int,default=30);p.add_argument('--threshold',type=int,default=45);p.add_argument('--min-pixels',type=int,default=1);p.add_argument('--exclude-edge',action='store_true');p.add_argument('--pixel-um',type=float);p.add_argument('--engine',choices=['fiji','preview'],default='fiji');p.add_argument('--no-excel',action='store_true');p.add_argument('--independent-replicates',action='store_true');args=p.parse_args()
    if args.input:
        if not args.output:p.error('--output required')
        run(args.input,args.output,args.channel,args.prominence,args.threshold,args.min_pixels,args.exclude_edge,args.pixel_um,args.engine,excel=not args.no_excel,independent=args.independent_replicates)
    else:gui()
