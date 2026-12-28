"""V6 result packaging. Existing condition workbook formulas are retained."""
from pathlib import Path
import itertools, re, math, json
import numpy as np
import xlsxwriter
from PIL import Image
import sg_analyzer as old
import sg_workbook
from sg_workbook import ENDPOINTS, SECTIONS

def clean(c):
    return re.sub(r'[^\w.-]+','_',c).strip('._')[:80] or 'Condition'

def styles(w):
    return (w.add_format({'bold':True,'bg_color':'#16334A','font_color':'white','font_size':16,'valign':'vcenter'}),w.add_format({'bold':True,'bg_color':'#087D74','font_color':'white','text_wrap':True,'valign':'vcenter'}),w.add_format({'bold':True,'bg_color':'#E4F2F1','font_color':'#16334A'}),w.add_format({'text_wrap':True,'font_color':'#516779','valign':'vcenter'}),w.add_format({'num_format':'0.000'}),w.add_format({'num_format':'0.0%'}),w.add_format({'num_format':'0'}),w.add_format({'num_format':'0.000E+00'}))
def safe(v):
    if isinstance(v,np.generic):v=v.item()
    if isinstance(v,float) and not math.isfinite(v):return None
    if isinstance(v,(dict,list,tuple)):return json.dumps(v,ensure_ascii=False)
    return v

def table(sh,header,rows,head,widths=None,start=0):
    sg_workbook.check_rows(sh.name,start+len(rows))
    sh.hide_gridlines(2);sh.write_row(start,0,header,head);sh.set_row(start,30);sh.freeze_panes(start+1,1)
    for i,rr in enumerate(rows,start+1):
        sh.write_row(i,0,[safe(v) for v in rr])
    if rows:sh.autofilter(start,0,start+len(rows),len(header)-1)
    for i in range(len(header)):sh.set_column(i,i,widths[i] if widths else 22)

def condition_files(names,method,runid):
    """{condition: file name of its workbook} (V10.3: also used to copy each workbook next to its images)."""
    prefix='' if method=='Not specified' else clean(method)+'_'
    condition_paths={}; reserved=set()
    for c in names:
        base=prefix+clean(c);fn=base+'_'+runid+'.xlsx';i=2
        while fn.casefold() in reserved or fn.casefold()=='global_comparison.xlsx':fn=f'{base}_{i}_{runid}.xlsx';i+=1
        reserved.add(fn.casefold());condition_paths[c]=fn
    return condition_paths

def export_all(out,rows,gs,settings,used,names,by,stats,reps,qc,comparisons,log,errors,edits,audits=None,progressive_details=None,hierarchy=None):
    out=Path(out); runid=settings['Run ID'];method=settings['Stress induction']
    condition_paths=condition_files(names,method,runid)
    for c in names:
        fn=condition_paths[c]
        sub={k:v for k,v in used.items() if v[0]==c}; g=[r for r in gs if r[0] in sub];q=[r for r in qc if r['Image'] in sub]; co=[r for r in comparisons if r[0] in sub]
        # Per-condition workbook: only that condition, no global figures or unrelated records.
        localsettings=dict(settings,Condition=c,**{'Analyzed images in condition':len(sub),'Manual correction images':sum(k in sub for k in edits)})
        sg_workbook.export(out/fn,by[c],g,localsettings,sub,[c],{c:by[c]},[],[r for r in reps if r[1]==c],q,co,[],[],individual=True,show_figures=len(names)==1,hierarchy={k:hierarchy[k] for k in sub} if hierarchy is not None else None)
    if len(names)>1:
        with xlsxwriter.Workbook(str(out/f'Global_Comparison_{runid}.xlsx'),{'strings_to_formulas':False,'strings_to_urls':False}) as w:
            title,head,section,note,dec,pct,integer,pval=styles(w)
            ov=w.add_worksheet('Overview');fig=w.add_worksheet('Figures');pa=w.add_worksheet('All comparisons');st=w.add_worksheet('Statistical tests');rep=w.add_worksheet('Replicates')
            ov.hide_gridlines(2);ov.set_column(0,0,52);ov.set_column(1,len(names),19);end=max(3,len(names));ov.merge_range(0,0,0,end,'SG ANALYSER TOMADI V10 | GLOBAL COMPARISON',title);ov.set_row(0,31)
            ov.merge_range(1,0,1,end,f'{method} | {len(used)} images | {len(rows)} cells | {settings["Engine"]} | {settings["Mode"]}',note);ov.set_row(1,30)
            ov.merge_range(2,0,2,end,'Descriptive summaries of exported data. Open each condition workbook for live formulas. '+('WARNING: input errors or unresolved pairs; review Technical_data.' if errors or settings.get('Unresolved file pairs') else 'Review control images before interpretation.'),note);ov.set_row(2,35)
            ov.write_row(4,0,['Measurement']+names,head);ov.set_row(4,28);ov.freeze_panes(5,1)
            for i,c in enumerate(names,1):ov.write_url(3,i,'external:'+condition_paths[c],None,'Open '+c)
            metrics={c:old.metrics(by[c]) for c in names};r=5
            for i,l in enumerate(old.LABELS):
                if i in SECTIONS:ov.merge_range(r,0,r,len(names),SECTIONS[i],section);r+=1
                ov.write(r,0,l)
                for j,c in enumerate(names,1):
                    value=safe(metrics[c][i]);fmt=pct if i in old.PERCENT else integer if i in old.INTEGER else dec
                    if value is None:ov.write_blank(r,j,None,fmt)
                    else:ov.write(r,j,value,fmt)
                r+=1
            fig.hide_gridlines(2);fig.set_column(0,15,12);fig.merge_range(0,0,0,15,'FIGURES | '+method.upper(),title);fig.set_row(0,30);fig.merge_range(1,0,1,15,'Control comparisons on plots; selected comparisons in the next tab. Panels use identical y scales. No stars without eligible independent replicates.',note);fig.set_row(1,32)
            r=3
            for stem,label,_,_ in ENDPOINTS:
                p=out/'Graphs'/f'{stem}.png';fig.merge_range(r,0,r,15,label,section);r+=1
                with Image.open(p) as im:ww,hh=im.size;dpi=im.info.get('dpi',(300,300))[0]
                scale=min(1.,1200/(ww*96/dpi));fig.insert_image(r,0,str(p),{'x_scale':scale,'y_scale':scale,'object_position':3});r+=math.ceil(hh*96/dpi*scale/20)+3
            look={(r[0],r[2],r[3]):r for r in stats if r[3] and r[1]!='Not tested'};notes={r[0]:r[-1] for r in stats if r[1]=='Not tested'};pr=[]
            for stem,label,k,factor in ENDPOINTS:
                for a,b in itertools.combinations(names,2):
                    aa=[r[k]*factor for r in by[a] if r[k] is not None];bb=[r[k]*factor for r in by[b] if r[k] is not None];ma=float(np.mean(aa)) if aa else None;mb=float(np.mean(bb)) if bb else None;test=look.get((stem,a,b));pr.append([label,a,b,len(aa),len(bb),ma,mb,mb-ma if ma is not None and mb is not None else None,test[4] if test else None,test[5] if test else None,(test[6] or test[12]) if test else 'Not tested',test[-1] if test else notes.get(stem,'Not tested')])
            table(pa,['Endpoint','Condition A','Condition B','Cells A','Cells B','Cell mean A','Cell mean B','Difference B−A','p raw','p adjusted','Significance','Note'],pr,head,[29,19,19,12,12,16,16,18,14,14,15,65]);pa.set_column(8,9,14,pval)
            import sg_report;table(st,sg_report.STATS_HEAD,stats,head,sg_report.STATS_WIDTHS);st.set_column(4,5,15,pval);st.set_column(11,11,16,pval)
            if hierarchy is not None:
                import sg_experiments
                sg_experiments.write_levels(w,hierarchy,rows)
            table(rep,['Endpoint','Condition','Replicate','Eligible cells','Value'],reps,head)
    # Technical details are now readable in one workbook, no loose CSV files.
    technical=out/'Technical_data';technical.mkdir(exist_ok=True)
    with xlsxwriter.Workbook(str(technical/f'Analysis_details_{runid}.xlsx'),{'strings_to_formulas':False,'strings_to_urls':False}) as w:
        title,head,section,note,*_=styles(w)
        table(w.add_worksheet('Settings'),['Parameter','Value'],[[k,str(v)] for k,v in settings.items()],head,[44,115])
        table(w.add_worksheet('Image QC'),list(qc[0]),[list(x.values()) for x in qc],head)
        table(w.add_worksheet('Separation'),['Image','Count','Isolated areas','With separation','Estimated areas','Clusters'],comparisons,head,[55,18,18,18,18,18])
        table(w.add_worksheet('File report'),['Type','Message'],[['ERROR',e] for e in errors]+[['SCAN',l] for l in log],head,[16,120])
        table(w.add_worksheet('Metadata'),['Image','Condition','Biological replicate','Stress induction'],[[k,*v,method] for k,v in used.items()],head,[65,25,25,28])
        table(w.add_worksheet('Manual edits'),['Image','Action','Y pixel','X pixel'],[[k,a,y,x] for k,e in edits.items() for a in ('add','remove') for y,x in e.get(a,[])],head,[65,18,15,15])
        table(w.add_worksheet('Replicates'),['Endpoint','Condition','Replicate','Eligible cells','Value'],reps,head)
        def paged(title,headers,values,widths):
            chunk=min(900000,sg_workbook.EXCEL_MAX_ROWS-1)
            for i,start in enumerate(range(0,max(1,len(values)),chunk),1):
                name=title if i==1 else f'{title} {i}'
                table(w.add_worksheet(name),headers,values[start:start+chunk],head,widths)
        paged('Maxima audit',['Image','X (px)','Y (px)','Cell ID','Raw intensity','Source','Decision'],audits or [],[65,12,12,12,16,22,40])
        paged('Progressive separation',['Image','Cluster ID','Cell ID','X (px)','Y (px)','Peaks in cluster','Isolation threshold','Core area (µm²)','Estimated grown area (µm²)','Decision'],progressive_details or [],[65,12,12,12,12,18,19,21,24,65])
    # Exact machine-readable reproducibility file; not needed to read the results.
    (technical/f'Manual_edits_{runid}.json').write_text(json.dumps(edits,indent=2),encoding='utf-8')
    return [out/f for f in condition_paths.values()]
