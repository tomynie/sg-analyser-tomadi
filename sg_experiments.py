"""Experiment hierarchy and reusable cell-level results. No image reprocessing."""
from pathlib import Path
from collections import defaultdict
import re, json, math, itertools, hashlib, datetime, uuid
import numpy as np
from scipy import stats
import xlsxwriter
import sg_naming
ENDPOINTS=[('Mean_SG_area','Mean SG area (µm²)',7,1),('SG_count_per_cell','SG count per cell',2,1),('SG_positive_percent','SG-positive cells (%)',3,100)]
DEFAULT={'name':'','id':'','passage':'','date':'','design':'Matched','test':'Nonparametric','comparisons':'Control only','plot_level':'Cells / images','stars':'Lab Prism file (cells: mixed-effects + Dunnett)'}

def well_photo(name):
    # Only the pair immediately following the condition; never infer from a date.
    m=re.match(r'^\s*[A-Za-z]+[ _-]+(\d+)\.(\d+)(?=[ _.-]|$)',Path(name).stem)
    return (str(int(m[1])),str(int(m[2]))) if m else ('','')

def image_meta(used,experiment):
    return {k:{'condition':c,'experiment':r or experiment.get('id',''),'well':well_photo(k)[0],'photo':well_photo(k)[1], 'passage':experiment.get('passage',''),'date':experiment.get('date','')} for k,(c,r) in used.items()}

# Last column of 'Image summaries': which hierarchy levels an image actually enters (E7).
# Wells need a recognized well number; experiments also need an experiment ID.
LEVELS_FULL='Well + experiment'
def level_status(experiment,well,values):
    if not values:return 'Not included (no eligible cells)'
    if not well:return 'Not included (well/photo not recognized)'
    return LEVELS_FULL if experiment else 'Well only (experiment ID missing)'

def missing_from_level(images,stem,level):
    """Images with eligible cells for this endpoint that the Wells/Experiments level leaves out."""
    ok={'Wells':(LEVELS_FULL,'Well only (experiment ID missing)'),'Experiments':(LEVELS_FULL,)}.get(level)
    if ok is None:return []
    return [r[5] for r in images if r[0]==stem and r[6] and r[8] not in ok]

def summarize(rows,im):
    # All cells pooled within a well; equal weight to eligible wells within an experiment.
    images=[]; wells=[]; exps=[]
    for stem,label,col,factor in ENDPOINTS:
        wi=defaultdict(list); ex=defaultdict(list); by=defaultdict(list)
        for r in rows:
            if r[col] is not None:by[r[0]].append(float(r[col])*factor)
        for k,m in sorted(im.items()):
            v=by[k]; e,c,w,p=[m[x] for x in ('experiment','condition','well','photo')]
            images.append([stem,e,c,w,p,k,len(v),float(np.mean(v)) if v else None,level_status(e,w,v)])
            if w and v:wi[e,c,w].extend(v)
        for (e,c,w),v in sorted(wi.items()):
            val=float(np.mean(v));wells.append([stem,e,c,w,len(v),val]);ex[e,c].append((len(v),val))
        for (e,c),v in sorted(ex.items()):
            if e:exps.append([stem,c,e,sum(x[0] for x in v),float(np.mean([x[1] for x in v]))])
    return images,wells,exps

def issue(im):
    if any(not m['experiment'] for m in im.values()):return 'Experiment IDs missing.'
    if any(not m['well'] or not m['photo'] for m in im.values()):return 'Some well/photo numbers are unrecognized.'
    keys=[(m['experiment'],m['condition'],m['well'],m['photo']) for m in im.values()]
    if len(set(keys))!=len(keys):return 'Duplicate experiment/condition/well/photo identifiers; review metadata.'
    hashes=[m['signal_sha256'] for m in im.values() if m.get('signal_sha256')]
    if len(set(hashes))!=len(hashes):return 'Identical source image bytes detected; review duplicate images.'
    return ''

ALPHA=0.05
EPS=float(np.finfo(float).eps)

def adjusted(comp):
    """Holm over the planned family. Not-testable contrasts (p None) keep q None but still
    count in the family size (P0.8: never more lenient than V7)."""
    m=len(comp);last=0
    for k,i in enumerate(sorted((i for i in range(m) if comp[i][2] is not None),key=lambda i:comp[i][2])):
        last=max(last,min(1.,(m-k)*comp[i][2]));comp[i][3]=last
    return comp

def essentially_constant(se,scale):
    """Same rule as R's t.test: standard error below 10 machine epsilons of the mean(s)."""
    return se==0 or se<10*EPS*scale

def smallest_p(test,x,y):
    """Smallest two-sided p the exact test can return with these sample sizes (0 for t tests)."""
    if test=='Wilcoxon':return min(1.,2/2**int(np.count_nonzero(np.asarray(y)-np.asarray(x))))
    if test=='Mann-Whitney':return min(1.,2/math.comb(len(x)+len(y),len(x)))
    return 0.

def effect(paired,x,y):
    """Difference B-A (mean of paired differences, or difference of means), 95% CI (t; Welch if independent)."""
    x,y=np.asarray(x,float),np.asarray(y,float)
    if paired:
        d=y-x;eff=float(d.mean());se=float(d.std(ddof=1)/np.sqrt(len(d)));df=len(d)-1;scale=abs(eff)
    else:
        eff=float(y.mean()-x.mean());vx,vy=x.var(ddof=1)/len(x),y.var(ddof=1)/len(y);se=float(np.sqrt(vx+vy));scale=max(abs(x.mean()),abs(y.mean()))
        df=(vx+vy)**2/(vx**2/(len(x)-1)+vy**2/(len(y)-1)) if se>0 else float('nan')
    if essentially_constant(se,scale):return eff,None,None,True
    h=float(stats.t.ppf(.975,df))*se;return eff,eff-h,eff+h,False

def tests(names,repmap,experiment):
    """Returns omnibus label/p, posthoc name, comparisons and note; all contrasts Holm adjusted.
    Each comparison is [A, B, p, q, info]; info: effect B-A, 95% CI (t), experiments used,
    smallest reachable adjusted p and the conclusion. p is None when the test is not defined."""
    matched=experiment.get('design')=='Matched'; param=experiment.get('test')=='Parametric'
    control=next((c for c in names if c.casefold()=='control'),None)
    if experiment.get('comparisons')=='Control only' and not control:raise ValueError('No Control condition for requested comparisons.')
    pairs=[(a,b) for a,b in itertools.combinations(names,2) if experiment.get('comparisons')!='Control only' or control in (a,b)]
    omnibus_note=''
    if matched:
        ids=sorted(set.intersection(*(set(repmap[c]) for c in names)))
        if len(ids)<3:raise ValueError('Fewer than 3 complete matched biological experiments.')
        groups=[np.array([repmap[c][e] for e in ids]) for c in names]
        if param:
            # Repeated-measures one-way ANOVA: remove experiment/block effect.
            a=np.array(groups).T;n,k=a.shape;grand=a.mean();ss_c=n*np.sum((a.mean(0)-grand)**2);res=a-a.mean(0)-a.mean(1)[:,None]+grand;ss_e=np.sum(res**2)
            if essentially_constant(math.sqrt(ss_e/((n-1)*(k-1))),float(np.max(np.abs(a)))):
                p=None;omnibus_note='Omnibus not testable (zero residual variance). '
            else:p=float(stats.f.sf((ss_c/(k-1))/(ss_e/((n-1)*(k-1))),k-1,(n-1)*(k-1)))
            omnibus='Repeated-measures ANOVA';post='Paired t-Holm'
        else:
            if len(names)>2:p=float(stats.friedmanchisquare(*groups).pvalue) if np.any(np.ptp(np.array(groups),axis=0)) else 1.;omnibus='Friedman'
            else:p=None;omnibus='No omnibus (2 groups)'
            post='Wilcoxon-Holm'
        test='Paired t' if param else 'Wilcoxon'
        vec=lambda c:groups[names.index(c)]
        def pair(a,b):
            x,y=vec(a),vec(b);d=y-x
            if np.all(d==0):return (None,'Not testable (identical values in every experiment)') if param else (1.,'')
            if param:
                if effect(True,x,y)[3]:return None,'Not testable (zero variance: the same difference in every experiment)'
                return float(stats.ttest_rel(x,y).pvalue),''
            return float(stats.wilcoxon(x,y,alternative='two-sided').pvalue),''
        used=lambda a,b:str(len(ids))
        note=f'{len(ids)} complete matched experiments; equal-weight well means; Holm over selected contrasts.'
    else:
        if any(len(repmap[c])<3 for c in names):raise ValueError('Fewer than 3 independent experiments in a group.')
        allids=[e for c in names for e in repmap[c]]
        if len(set(allids))!=len(allids):raise ValueError('Shared experiment IDs: choose Matched design.')
        groups=[np.array(list(repmap[c].values())) for c in names]
        allv=np.concatenate(groups)
        if not np.ptp(allv):p=1.
        elif param and essentially_constant(math.sqrt(sum(float(np.sum((g-g.mean())**2)) for g in groups)/(len(allv)-len(groups))),float(np.max(np.abs(allv)))):
            p=None;omnibus_note='Omnibus not testable (zero variance within every group). '
        else:p=float((stats.f_oneway if param else stats.kruskal)(*groups).pvalue)
        omnibus='One-way ANOVA' if param else 'Kruskal-Wallis';post='Welch t-Holm' if param else 'Mann-Whitney-Holm'
        test='Welch t' if param else 'Mann-Whitney'
        vec=lambda c:groups[names.index(c)]
        def pair(a,b):
            x,y=vec(a),vec(b)
            if np.ptp(np.r_[x,y])==0:return (None,'Not testable (identical values in every experiment)') if param else (1.,'')
            if param and effect(False,x,y)[3]:return None,'Not testable (zero variance in both groups)'
            return float((stats.ttest_ind(x,y,equal_var=False) if param else stats.mannwhitneyu(x,y,alternative='two-sided')).pvalue),''
        used=lambda a,b:f'{len(vec(a))} vs {len(vec(b))}'
        note='Independent experiments; equal-weight well means; Holm over selected contrasts.'
    results=[(a,b,*pair(a,b)) for a,b in pairs]
    comp=[[a,b,p_,None] for a,b,p_,_ in results]
    if any(x[2] is not None and not math.isfinite(x[2]) for x in comp):raise ValueError('Undefined pairwise test.')
    adjusted(comp)
    m=len(comp)
    for c,(a,b,p_,why) in zip(comp,results):
        eff,lo,hi,_=effect(matched,vec(a),vec(b))
        reach=min(1.,m*smallest_p(test,vec(a),vec(b)))
        q=c[3]
        if p_ is None:concl=why
        elif reach>=ALPHA and q<ALPHA:concl=f'Significant only with the asymptotic approximation (tied values); the exact test cannot go below adjusted p = {reach:.3g}'
        elif q<ALPHA:concl='Significant'
        elif reach>=ALPHA:concl=f'Inconclusive by design (smallest possible adjusted p = {reach:.3g})'
        else:concl='Not significant (see 95% CI for compatible effects)'
        c.append({'effect':eff,'ci_low':lo,'ci_high':hi,'experiments':used(a,b),'smallest_adjusted_p':reach,'conclusion':concl})
    return omnibus,p if p is None or math.isfinite(p) else None,post,comp,omnibus_note+note

def n_contrasts(names,experiment):
    k=len(names);control=any(c.casefold()=='control' for c in names)
    return max(0,k-1) if experiment.get('comparisons')=='Control only' and control else k*(k-1)//2

def design_warning(names,experiment,n_experiments=None):
    """Point 6 of P0.8: say before the analysis when the selected test cannot reach p < 0.05."""
    m=n_contrasts(names,experiment)
    if experiment.get('test')=='Parametric' or m==0:return ''
    need=next((n for n in range(3,51) if reachable(n,m,experiment)<ALPHA),None)
    label=f"{experiment.get('design','Matched').lower()} nonparametric test, {m} comparison(s)"
    if n_experiments is None:
        return f'With the {label}, at least {need} experiments are needed before any comparison can reach p < 0.05.'
    if n_experiments<3:return ''              # no p-values below three experiments anyway (existing rule)
    r=reachable(n_experiments,m,experiment)
    if r<ALPHA:return ''
    return (f'WARNING: with {n_experiments} experiments, the {label} cannot reach p < 0.05 (smallest possible adjusted p = {r:.3g}). '
            f'Comparisons will be reported as "Inconclusive by design", not as absence of effect. At least {need} experiments are needed; the parametric test has no such floor.')

def reachable(n_experiments,n_contrasts,experiment,n_other=None):
    """Smallest adjusted p the selected test can reach (for the warning before analysis)."""
    nonparam=experiment.get('test')!='Parametric'
    if not nonparam:return 0.
    if experiment.get('design')=='Matched':return min(1.,n_contrasts*2/2**n_experiments)
    return min(1.,n_contrasts*2/math.comb(n_experiments+(n_other or n_experiments),n_experiments))

def archive(out,runid,rows,im,settings,experiment,complete,confirmed):
    p=Path(out)/'Technical_data'/f'Experiment_data_{runid}.json'
    p.parent.mkdir(exist_ok=True)
    keys=('engine','prominence','threshold','min_pixels','count_min','channel','exclude_edge','split','pixel_um','strict','exclude_edge_maxima','bg_radius','sigma_min','sigma_max','local_min','corrected_area','max_pixels','min_circularity','reject_shape_count','split_method')
    cfg={k:settings.get(k) for k in keys};cfg['Fiji jar name']=Path(settings.get('Fiji jar') or '').name
    cfg['Fiji jar SHA256']=settings.get('Fiji jar SHA256','')
    data={'schema':'TomadiExperiment/1','run_id':runid,'method':settings['Stress induction'],'settings':cfg,'experiment':experiment,'complete':complete,'confirmed':confirmed,'images':im,'cells':rows}
    p.write_text(json.dumps(data,ensure_ascii=False,allow_nan=False),encoding='utf-8');return p

def write_levels(w,im,rows,condition=None):
    from sg_results_v5 import table,styles
    _,head,*_=styles(w)
    if condition is not None:im={k:m for k,m in im.items() if m['condition']==condition};rows=[r for r in rows if r[0] in im]
    images,wells,exps=summarize(rows,im)
    table(w.add_worksheet('Image summaries'),['Endpoint','Experiment','Condition','Well','Photo','Image','Eligible cells','Mean','Hierarchy levels'],images,head,[28,22,22,12,12,55,18,18,38])
    table(w.add_worksheet('Well summaries'),['Endpoint','Experiment','Condition','Well','Eligible cells','Mean'],wells,head,[28,22,22,12,18,18])
    table(w.add_worksheet('Experiment summaries'),['Endpoint','Condition','Experiment','Eligible cells','Mean of well means'],exps,head,[28,22,22,18,24])
    table(w.add_worksheet('Image metadata'),['Image','Condition','Experiment','Well','Photo','Passage','Acquisition date'],[[k,m['condition'],m['experiment'],m['well'],m['photo'],m['passage'],m['date']] for k,m in sorted(im.items())],head,[55,22,22,12,12,15,20])

def merge_warning(paths,experiment):
    """Design warning shown before merging archives (shared by both interfaces); '' if it cannot be computed."""
    try:
        imgs=[m_ for p_ in paths for m_ in json.loads(Path(p_).read_text(encoding='utf-8')).get('images',{}).values()]
        bycond=defaultdict(set)
        for m_ in imgs:bycond[m_['condition'].casefold()].add(m_['experiment'])
        n_exp=len(set.intersection(*bycond.values())) if experiment['design']=='Matched' else min(map(len,bycond.values()))
        return design_warning(sorted({m_['condition'] for m_ in imgs}),experiment,n_exp)
    except Exception:return ''

def merge(paths,destination,experiment,confirmed=False):
    import sg_report,sg_prism
    packs=[json.loads(Path(p).read_text(encoding='utf-8')) for p in paths]
    if not packs or any(p.get('schema')!='TomadiExperiment/1' for p in packs):raise ValueError('Select Tomadi Experiment_data JSON files (V7 to V10).')
    if len({p['run_id'] for p in packs})!=len(packs):raise ValueError('Same analysis selected twice.')
    first=packs[0]
    if any(p['method']!=first['method'] or p['settings']!=first['settings'] for p in packs):raise ValueError('Stress methods or analysis settings differ. Do not combine incompatible runs.')
    im={};rows=[];meta={};seen=set();exp_meta={};canonical={};hashes=set()
    for p in packs:
        for k,m in p['images'].items():
            if not m['experiment'] or not m['well'] or not m['photo']:raise ValueError('Every imported image needs experiment, well and photo IDs.')
            m=dict(m);m['condition']=canonical.setdefault(m['condition'].casefold(),m['condition'])
            ident=(m['experiment'],m['condition'].casefold(),m['well'],m['photo'])
            if ident in seen:raise ValueError('Duplicate image identity: '+str(ident))
            digest=m.get('signal_sha256')
            if digest and digest in hashes:raise ValueError('Identical source image already imported: '+k)
            if digest:hashes.add(digest)
            seen.add(ident);key=p['run_id']+'/'+k;im[key]=m;meta[key]=(m['condition'],m['experiment'])
            e=m['experiment']; sig=(m['passage'],m['date'])
            if e in exp_meta and any(a and b and a!=b for a,b in zip(exp_meta[e],sig)):raise ValueError('Conflicting passage/date for experiment '+e)
            exp_meta[e]=tuple(a or b for a,b in zip(exp_meta.get(e,('','')),sig))
        for r in p['cells']:rows.append([p['run_id']+'/'+r[0],*r[1:]])
    rid=sg_naming.run_id(first['method']);out=Path(destination)/('SG_V10_Merged_'+rid);out.mkdir(parents=True,exist_ok=False)
    reason='' if all(p['complete'] for p in packs) else 'At least one input analysis was incomplete.'
    names,by,sr,rr=sg_report.report(out,rows,meta,confirmed,reason,first['method'],hierarchy=im,experiment=experiment)
    from sg_results_v5 import table,styles
    with xlsxwriter.Workbook(str(out/f'Global_Comparison_{rid}.xlsx'),{'strings_to_formulas':False,'strings_to_urls':False}) as w:
        _,head,*_=styles(w);sh=w.add_worksheet('Overview');table(sh,['Item','Value'],[['Stress induction',first['method']],['Source runs',len(packs)],['Images',len(im)],['Cells',len(rows)],['Design',experiment['design']],['Test',experiment['test']],['Input complete',not bool(reason)],['Independence confirmed',confirmed]],head,[35,70]);write_levels(w,im,rows)
        table(w.add_worksheet('Statistical tests'),sg_report.STATS_HEAD,sr,head,sg_report.STATS_WIDTHS)
        import sg_analyzer as old
        table(w.add_worksheet('Cells'),old.HEAD+['Condition','Experiment','Well','Photo'],[r+[im[r[0]][x] for x in ('condition','experiment','well','photo')] for r in rows],head,[60,12,12,12,12,12,12,18,22,22,12,12]);fig=w.add_worksheet('Figures');fig.set_column(0,14,12)
        from PIL import Image
        y=0
        for stem,label,_,_ in ENDPOINTS:
            fp=out/'Graphs'/f'{stem}.png';fig.write(y,0,label,head)
            with Image.open(fp) as img:ww,hh=img.size;dpi=img.info.get('dpi',(300,300))[0]
            scale=min(1.,1000/(ww*96/dpi));fig.insert_image(y+1,0,str(fp),{'x_scale':scale,'y_scale':scale});y+=math.ceil(hh*96/dpi*scale/20)+4
    sg_prism.export(out,rid,first['method'],names,by,rr,sr,meta,matched=experiment['design']=='Matched',hierarchy=im,experiment=experiment,settings={'Engine':first['settings'].get('engine',''),'Mode':(first['settings'].get('split_method','')+' estimated') if first['settings'].get('split') else 'Conservative',**first['settings']})
    for f in (out/'Graphs').iterdir():f.rename(f.with_name(rid+'_'+f.name))
    # Merged output can be opened in Prism; source archives remain immutable. Do not archive merge again to avoid duplicate provenance.
    (out/f'Sources_{rid}.json').write_text(json.dumps([{'run_id':p['run_id'],'source':str(path)} for p,path in zip(packs,paths)],indent=2),encoding='utf-8')
    return out
