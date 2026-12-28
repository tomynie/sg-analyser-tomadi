import csv, re, math
from collections import defaultdict
from pathlib import Path
import numpy as np
from scipy import stats
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
ALIASES={'ala':'Alanine','asn':'Asparagine','thr':'Threonine','val':'Valine','gln':'Glutamine','gly':'Glycine','pro':'Proline','ctrl':'Control','control':'Control','controle':'Control'}
def mapping(folder,images):
    p=folder/'conditions.csv'; result={}
    if p.exists():
        with p.open(encoding='utf-8-sig',newline='') as f:
            sample=f.read(4096); f.seek(0)
            for r in csv.DictReader(f,dialect=csv.Sniffer().sniff(sample,delimiters=',;\t')):
                key=r['Image'].strip().replace('\\','/'); c=r['Condition'].strip(); rep=(r.get('Replicate') or '').strip()
                if not c or key in result:raise ValueError('conditions.csv: empty or duplicate entry')
                result[key]=(ALIASES.get(c.lower(),c),rep)
        if set(result)!=set(images):raise ValueError('conditions.csv must list exactly all analyzed TIFF relative paths')
    else:
        for name in images:
            p=Path(name); c=p.parts[0] if len(p.parts)>1 else re.split(r'[_ ]',p.stem)[0]
            result[name]=(ALIASES.get(c.lower(),c),'')
    return result

def order(meta):return sorted({c for c,r in meta.values()},key=lambda c:(c.lower()!='control',c.lower()))
def dunn(groups,names):
    v=np.concatenate(groups); n=len(v); ranks=stats.rankdata(v); _,ties=np.unique(v,return_counts=True)
    var=n*(n+1)/12-sum(float(t)**3-t for t in ties)/(12*(n-1)); means=[]; k=0
    for g in groups:means.append(ranks[k:k+len(g)].mean());k+=len(g)
    rows=[]
    for i in range(len(names)):
        for j in range(i+1,len(names)):
            z=abs(means[i]-means[j])/math.sqrt(var*(1/len(groups[i])+1/len(groups[j]))) if var>0 else 0
            rows.append([names[i],names[j],float(2*stats.norm.sf(z)),None])
    last=0
    for k,i in enumerate(sorted(range(len(rows)),key=lambda i:rows[i][2])):
        last=max(last,min(1,(len(rows)-k)*rows[i][2]));rows[i][3]=last
    return rows

# V10.3: the stars of the graphs, like the lab Prism file (see sg_labstats).
LAB_STARS='Lab Prism file (cells: mixed-effects + Dunnett)'
EXPERIMENT_STARS='Biological experiments (Tomadi tests)'
LAB_TITLE={'SG_count_per_cell':'Mean SG/cell','Mean_SG_area':'Mean SG area'}
LAB_NOTE=('Stars: mixed-effects analysis (REML, matching across rows, Geisser-Greenhouse) + Dunnett vs Control on the cells, '
          'as in the lab Prism file. Cells are not independent biological replicates.')
def stars(p):return '****' if p<.0001 else '***' if p<.001 else '**' if p<.01 else '*' if p<.05 else 'ns'

# Inferential-test table (P0.8): effect, CI, experiments used, smallest reachable adjusted p and conclusion; Note stays last.
STATS_HEAD=['Endpoint','Test','Group 1','Group 2','p raw','p adjusted','Significance','Effect (B−A)','95% CI (t) low','95% CI (t) high','Experiments used','Smallest reachable adjusted p','Conclusion','Note']
STATS_WIDTHS=[28,24,20,20,14,14,13,14,14,14,12,16,48,70]
def stat_row(stem,test,a,b,p,q,note,info=None,sig=None):
    i=info or {}
    if sig is None:sig=stars(q) if q is not None else ''
    return [stem,test,a,b,p,q,sig,i.get('effect'),i.get('ci_low'),i.get('ci_high'),i.get('experiments',''),i.get('smallest_adjusted_p'),i.get('conclusion',''),note]

def report(out,rows,meta,independent=False,block_reason='',method='Not specified',hierarchy=None,experiment=None):
    names=order(meta); by=defaultdict(list); byrep=defaultdict(list); repids=defaultdict(set)
    for r in rows:
        c,rep=meta[r[0]];by[c].append(r)
        if rep:byrep[c,rep].append(r);repids[rep].add(c)
    import sg_experiments as exp
    experiment=experiment or exp.DEFAULT
    levels=exp.summarize(rows,hierarchy) if hierarchy is not None else None
    level_reps=levels[2] if levels is not None else None
    reason=''
    if block_reason:reason=block_reason
    elif len(names)<2:reason='Only one condition.'
    elif not independent:reason='Independent biological replicates not confirmed.'
    elif hierarchy is not None:reason=exp.issue(hierarchy)
    elif any(not r for c,r in meta.values()):reason='Missing replicate identifiers.'
    elif any(len(x)>1 for x in repids.values()):reason='Possible paired design: replicate IDs shared across conditions.'
    elif len(names)<2:reason='Only one condition.'
    graphs=out/'Graphs';graphs.mkdir(exist_ok=True); sr=[]; rr=[]
    for stem,ylabel,col,factor in [('Mean_SG_area','Mean SG area (µm²)',7,1),('SG_count_per_cell','SG number / cell',2,1),('SG_positive_percent','SG-positive cells (%)',3,100)]:
        vals={c:np.array([r[col]*factor for r in by[c] if r[col] is not None]) for c in names}; reps={c:[] for c in names}
        if level_reps is not None:
            entries=[r for r in level_reps if r[0]==stem]; rr.extend(entries)
            repmap={c:{r[2]:r[4] for r in entries if r[1]==c} for c in names}
            if experiment.get('design')=='Matched':
                common=sorted(set.intersection(*(set(repmap[c]) for c in names))) if names else []
                reps={c:[repmap[c][e] for e in common] for c in names}
            else:reps={c:list(repmap[c].values()) for c in names}
        else:
            for (c,rep),rs in sorted(byrep.items()):
                v=[r[col]*factor for r in rs if r[col] is not None]
                if v:reps[c].append(float(np.mean(v)));rr.append([stem,c,rep,len(v),reps[c][-1]])
        why=reason or ('Fewer than 3 eligible biological experiments in at least one group.' if any(len(reps[c])<3 for c in names) else '')
        comp=[];test_note=''
        if not why and level_reps is not None:
            try:
                omnibus,p,post,comp,test_note=exp.tests(names,repmap,experiment)
                sr.append(stat_row(stem,omnibus,'All conditions','',p,None,test_note,{'conclusion':'Not testable (zero variance)' if test_note.startswith('Omnibus not testable') else ''},sig=''))
                for a,b,p,q,info in comp:sr.append(stat_row(stem,post,a,b,p,q,test_note,info))
                test_note=omnibus+'; '+post+'; '+test_note
            except ValueError as exc:why=str(exc)
        elif not why:
            gs=[np.array(reps[c]) for c in names];h,p=stats.kruskal(*gs) if np.ptp(np.concatenate(gs)) else (0.,1.)
            sr.append(stat_row(stem,'Kruskal-Wallis','All conditions','',float(p),None,'Replicate means',sig=''))
            comp=dunn(gs,names)
            for a,b,p,q in comp:sr.append(stat_row(stem,'Dunn-Holm',a,b,p,q,'All pairwise contrasts adjusted'))
            test_note='Kruskal–Wallis; Dunn–Holm.'
        if why:sr.append(stat_row(stem,'Not tested','','',None,None,why,sig=''))
        # V10.3: stars of the graphs computed like the lab Prism file (mixed-effects + Dunnett vs Control on the cells),
        # unless the experiment settings ask for the experiment-level tests above.
        lab=None
        if col in (2,7) and experiment.get('stars',LAB_STARS)==LAB_STARS:
            import sg_labstats
            lab=sg_labstats.analyse({c:[float(x) for x in vals[c]] for c in names},LAB_TITLE[stem])
            comp=[(a,b,None,p) for a,b,p in sg_labstats.stars_vs_control(lab)]
            test_note=LAB_NOTE if 'problem' not in lab else 'Lab Prism test not possible: '+lab['problem']
        # V10.2: drawn like the lab's Prism 8 graphs (11.09.26 Heat Shock): column scatter, mean with error bars,
        # Prism colours and symbols, dotted zero line, offset X axis, labels at 45 degrees, coloured brackets vs Control.
        panels=panel_groups(names)
        plt.rcParams.update({'font.family':'Arial','svg.fonttype':'none','pdf.fonttype':42})
        fig,axes=plt.subplots(1,len(panels),figsize=(max(4.6,sum(max(3.2,.95*len(g)+1.3) for g in panels)),6.4),sharey=True,squeeze=False)
        plot_values={}; centers={}
        for c in names:
            dots=vals[c];center=np.asarray(reps[c]) if not why else dots
            if col==3:
                if not why:dots=center
                else:
                    im=defaultdict(list)
                    for r in by[c]:im[r[0]].append(r[3]*100)
                    dots=center=np.array([np.mean(v) for v in im.values()])
            level=experiment.get('plot_level','Cells / images')
            if levels is not None and level!='Cells / images':
                if level=='Wells':dots=np.array([r[5] for r in levels[1] if r[0]==stem and r[2]==c])
                else:dots=np.array([r[4] for r in levels[2] if r[0]==stem and r[1]==c])
                if why:center=dots
            plot_values[c]=dots;centers[c]=center
        spread=lambda v:(float(np.std(v,ddof=1)) if len(v)>1 else 0.) if why else (float(stats.sem(v)) if len(v)>1 else 0.)
        highs=[float(np.max(v)) for v in plot_values.values() if len(v)]
        highs+=[float(np.mean(v)+spread(v)) for v in centers.values() if len(v)]
        top=100. if col==3 else nice_top(max([1.,*highs]))
        step=top*.105; maxbr=0
        for ax,group in zip(axes[0],panels):
            palette={};used_colors=set()
            for c in group:
                color=condition_color(c,names)
                if color in used_colors:color=next((x for x in EXTRA_COLORS if x not in used_colors),color)
                palette[c]=color;used_colors.add(color)
            ax.axhline(0,color='black',lw=2.2,ls=(0,(1,3.2)),zorder=1,clip_on=False)          # dotted zero line
            for i,c in enumerate(group):
                dots=plot_values[c];center=centers[c];color=palette[c];marker=MARKERS[i%len(MARKERS)]
                if len(dots):ax.scatter(i+swarm(dots,top),dots,s=12,marker=marker,color=color,linewidths=0,zorder=3,clip_on=False)
                if len(center):
                    m=float(np.mean(center));e=spread(center)
                    ax.plot([i-.3,i+.3],[m,m],color=color,lw=3.2,zorder=5,solid_capstyle='butt')
                    if e:ax.errorbar(i,m,yerr=e,fmt='none',ecolor=color,elinewidth=1.8,capsize=11,capthick=1.8,zorder=5)
                if not why and (col!=3 or experiment.get('plot_level')=='Wells') and experiment.get('plot_level')!='Experiments':ax.scatter(np.full(len(center),i+.36),center,marker='D',s=24,facecolors='white',edgecolors=color,linewidths=1.3,zorder=6)
                if not len(dots):ax.text(i,.02,'No data',transform=ax.get_xaxis_transform(),ha='center',fontsize=10)
            ax.spines[['top','right']].set_visible(False);ax.spines[['left','bottom']].set_linewidth(1.6)
            ax.spines['bottom'].set_position(('outward',12));ax.spines['left'].set_bounds(0,top)   # (resets the ticks: before them)
            ax.set_xticks(range(len(group)),group,rotation=45,ha='right',rotation_mode='anchor',fontsize=19)
            ax.tick_params(axis='y',labelsize=19,width=1.6,length=7);ax.tick_params(axis='x',width=1.6,length=7)
            ax.set_ylabel(ylabel,fontsize=22);ax.set_xlabel('AAs',fontsize=22,labelpad=8)
            ax.set_xlim(-.6,len(group)-.4)
            control=next((c for c in group if c.casefold()=='control'),None)
            show=[x for x in comp if x[3] is not None and x[0] in group and x[1] in group and (control in x[:2] if control else len(group)<=3)]   # no bracket if not testable
            show.sort(key=lambda x:max(group.index(x[0]),group.index(x[1])))
            maxbr=max(maxbr,len(show))
            for k,(a,b,p,q,*_) in enumerate(show):
                x1,x2=sorted([group.index(a),group.index(b)]);y=top+(k+.35)*step;color=palette[group[x2]]
                ax.plot([x1,x1,x2,x2],[y-step*.12,y,y,y-step*.12],color=color,lw=1.4)
                ax.text((x1+x2)/2,y+step*.05,stars(q),ha='center',va='bottom',color=color,fontweight='bold',fontsize=21 if stars(q)!='ns' else 17)
        axes[0,0].set_ylim(0,top+(maxbr+.15)*step if maxbr else top*1.02);axes[0,0].set_yticks(nice_ticks(top))
        fig.set_figheight(6.4+.42*maxbr)
        note=('Dots = images; mean ± SD across images' if col==3 else 'Dots = cells; mean ± SD across cells')+(' (descriptive).\n'+test_note if lab is not None else ' (descriptive).\nNo significance testing: '+why) if why else ('Dots = experiment percentages' if col==3 else 'Dots = cells; diamonds = experiment means')+'; mean ± SEM across experiments.\n'+test_note
        if experiment.get('plot_level','Cells / images')!='Cells / images':
            level=experiment['plot_level'].lower();note=('Dots = '+level+'; mean ± SD across '+level+' (descriptive).\nNo significance testing: '+why if why else 'Dots = '+level+'; mean ± SEM across eligible experiments.\n'+test_note)
        missing=exp.missing_from_level(levels[0],stem,experiment.get('plot_level')) if levels is not None else []
        if missing:note+=f'\nWARNING:{len(missing)} image(s) with data are not in this {experiment["plot_level"].lower()} plot (well/experiment ID missing); see Image summaries.'
        fig.tight_layout(rect=(0,.08,1,1))
        fig.text(.02,.01,(method+' | ' if method!='Not specified' else '')+note,fontsize=7.5,color='#666666',wrap=True)
        for ext in ['png','pdf','svg']:fig.savefig(graphs/f'{stem}.{ext}',dpi=300,bbox_inches='tight')
        plt.close(fig)
    return names,by,sr,rr

REFERENCE_GROUPS=[['Glutamine','Glycine','Proline'],['Alanine','Asparagine','Threonine','Valine']]
# Colours and symbols of the lab's Prism graphs (Control black circles, then orange squares, blue triangles, green...).
PALETTE={'Control':'#000000','Glutamine':'#ff8000','Glycine':'#4d9cf5','Proline':'#12b812','Alanine':'#ff8000','Asparagine':'#4d9cf5','Threonine':'#12b812','Valine':'#e0218a'}
EXTRA_COLORS=['#8e44d6','#c9a000','#00a5a5','#e0218a','#7f7f7f','#a0522d']
MARKERS=['o','s','^','v','D','h','p','*']
def condition_color(c,names):
    return PALETTE.get(c, EXTRA_COLORS[names.index(c)%len(EXTRA_COLORS)])
def nice_top(v):
    """Upper end of the Y axis as Prism chooses it: the next multiple of a round step (165 -> 175, 14.8 -> 20)."""
    step=nice_step(v)
    return float(math.ceil(v/step-1e-9)*step) if v>0 else 1.
def nice_step(v):
    raw=max(v,1e-9)/7;mag=10**math.floor(math.log10(raw))
    return next(m*mag for m in (1,2,2.5,5,10) if m*mag>=raw)
def nice_ticks(top):
    step=nice_step(top);n=int(round(top/step))
    return [round(k*step,10) for k in range(n+1)]
def swarm(v,top,width=.34):
    """Horizontal offsets of a column scatter (dots of similar value side by side, like Prism), deterministic."""
    v=np.asarray(v,float);out=np.zeros(len(v))
    if len(v)<2:return out
    bins=np.floor(v/(max(top,1e-9)/60)).astype(int)
    for b in np.unique(bins):
        idx=np.where(bins==b)[0];n=len(idx)
        if n==1:continue
        pos=np.array([(k+1)//2*(1 if k%2 else -1) for k in range(n)],float)
        out[idx]=pos*min(.032,width/max(1,(n-1)/2))
    return np.clip(out,-width,width)
def panel_groups(names):
    """V10.3: one graph with every condition on the same line, Control first (no more 1/3, 2/3...)."""
    ctrl=[c for c in names if c.casefold()=='control']
    return [ctrl+[c for c in names if c not in ctrl]]
