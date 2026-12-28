"""Excel export for the Windows application. Uses its existing XlsxWriter dependency.
All summary calculations reference the exported cell data; plots/tests are run snapshots.
"""
from pathlib import Path
import itertools, math
import numpy as np
import xlsxwriter
from xlsxwriter.utility import xl_col_to_name as col
from PIL import Image
import sg_analyzer as old
import sg_report

# Same 29 measurements and section order as the laboratory reference workbook.
SECTIONS={0:'CELLS',8:'SG COUNTS',17:'SG SIZE'}
# Excel worksheet limit. XlsxWriter silently ignores (returns -1) any write past it,
# so every large table is either paginated or refused with an explicit error.
EXCEL_MAX_ROWS=1048576

def check_rows(sheet,last_row):
    """Raise if 0-based row index last_row does not fit in one Excel worksheet."""
    if last_row>=EXCEL_MAX_ROWS:
        raise ValueError(f"Excel export: sheet '{sheet}' would need {last_row+1:,} rows; Excel allows {EXCEL_MAX_ROWS:,}. "
                         "Nothing was truncated: split the run into smaller batches (fewer images per export).")

def pages(values,first_row):
    """Split values so that each page, written from row first_row, fits in a worksheet."""
    size=EXCEL_MAX_ROWS-first_row
    return [values[i:i+size] for i in range(0,len(values),size)] or [values]

ENDPOINTS=[('Mean_SG_area','Mean SG area (µm²)',7,1),('SG_count_per_cell','SG count per cell',2,1),('SG_positive_percent','SG-positive cells (%)',3,100)]

def export(path,rows,granules,settings,meta,names,by,statsrows,reprows,qc,comparisons,log,errors,individual=False,show_figures=False,hierarchy=None):
    with xlsxwriter.Workbook(str(path),{'strings_to_formulas':False,'strings_to_urls':False,'use_future_functions':True}) as w:
        navy='#16334A'; teal='#087D74'; pale='#E4F2F1'; ink='#20384A'
        title=w.add_format({'bold':True,'bg_color':navy,'font_color':'white','font_size':15,'valign':'vcenter'})
        head=w.add_format({'bold':True,'bg_color':teal,'font_color':'white','text_wrap':True,'valign':'vcenter','border':1,'border_color':'#C3D7DA'})
        section=w.add_format({'bold':True,'bg_color':pale,'font_color':navy,'bottom':1,'bottom_color':'#BCD7D7'})
        note=w.add_format({'font_color':'#516779','text_wrap':True,'valign':'vcenter','font_size':10})
        warning=w.add_format({'font_color':'#99451B','bg_color':'#FFF1DB','text_wrap':True,'valign':'vcenter','bold':True})
        text=w.add_format({'font_color':ink}); dec=w.add_format({'num_format':'0.000','font_color':ink}); integer=w.add_format({'num_format':'0','font_color':ink}); pct=w.add_format({'num_format':'0.0%','font_color':ink}); pval=w.add_format({'num_format':'0.000E+00','font_color':ink}); label=w.add_format({'font_color':ink,'indent':1}); link=w.add_format({'font_color':teal,'underline':1,'bold':True})
        ov=w.add_worksheet('Overview'); data=w.add_worksheet('SG Analysis'); figs=w.add_worksheet('Figures'); pairs=w.add_worksheet('Comparisons'); gr=w.add_worksheet('Granules'); audit=w.add_worksheet('Run details')
        for sh in (ov,data,figs,pairs,gr,audit):sh.hide_gridlines(2);sh.set_default_row(17)
        def write(sh,r,c,v,fmt=None):
            if v is None or isinstance(v,(float,np.floating)) and not math.isfinite(float(v)):sh.write_blank(r,c,None,fmt);return
            if isinstance(v,np.generic):v=v.item()
            sh.write(r,c,v,fmt or (dec if isinstance(v,float) else text))
        def banner(sh,r,c,end,t):sh.merge_range(r,c,r,end,t,title);sh.set_row(r,29)
        def table(sh,r,c,headers,values,widths=None,filter=False):
            check_rows(sh.name,r+len(values))
            sh.write_row(r,c,headers,head);sh.set_row(r,33)
            if widths:
                for i,x in enumerate(widths,c):sh.set_column(i,i,x)
            for k,rr in enumerate(values,r+1):
                for j,v in enumerate(rr,c):write(sh,k,j,v)
            if filter and values:sh.autofilter(r,c,r+len(values),c+len(headers)-1)
            return r+len(values)+1
        # First 8 columns preserve the exact source layout; condition and replicate are added.
        check_rows('SG Analysis',2+len(rows))
        last=3+len(rows); data.set_column(0,0,38);data.set_column(1,3,12);data.set_column(4,7,17);data.set_column(8,9,20);data.set_column(10,10,3);data.set_column(11,11,53)
        banner(data,0,0,9,'STRESS GRANULE ANALYSIS | CELL DATA')
        banner(data,0,11,12+len(names),'AUTOMATIC ANALYSIS | LIVE FORMULAS')
        data.merge_range(1,0,1,9,'One row per cell. Blank area = no individually measurable granule. Condition & replicate are recorded at export.',note);data.set_row(1,30)
        data.merge_range(1,11,1,12+len(names),'Descriptive cell-level statistics for this condition.' if individual else 'Descriptive cell-level statistics; pooled column is not an independent experimental group.',note)
        data.write_row(2,0,old.HEAD+['Condition','Biological replicate'],head);data.set_row(2,36);data.freeze_panes(3,2)
        for r,rr in enumerate(rows,3):
            for j,v in enumerate(rr+list(meta[rr[0]])):write(data,r,j,v,dec if j==7 else integer if j in range(1,7) else text)
        groups=names if individual else ['All cells']+names
        metrics_by=[old.metrics(rows)] if individual else [old.metrics(rows)]+[old.metrics(by[c]) for c in names]
        # Row indices match the lab's original sectioned table (row 5, 14 and 24).
        mr=[];k=3
        for i in range(len(old.LABELS)):
            if i in SECTIONS:k+=1
            mr.append(k);k+=1
        data.write(2,11,'Measurement',head)
        for j,c in enumerate(groups,12):data.write(2,j,c,head);data.set_column(j,j,19)
        for i,l in enumerate(old.LABELS):
            r=mr[i];
            if i in SECTIONS:
                for j in range(11,12+len(groups)):data.write_blank(r-1,j,None,section)
                data.write(r-1,11,SECTIONS[i],section)
            data.write(r,11,l,label)
        R=lambda c:f'${c}$4:${c}${last}'
        C,D,E,F,G,H,I=map(R,'CDEFGHI')
        for j,c in enumerate(groups,12):
            cc=col(j); cell=lambda i:f'{cc}{mr[i]+1}'; all_=j==12; crit=f'{cc}$3'
            su=lambda a:f'SUM({a})' if all_ else f'SUMIF({I},{crit},{a})'
            ss=lambda a:f'SUMSQ({a})' if all_ else f'SUMPRODUCT(--({I}={crit}),{a},{a})'
            # AGGREGATE (Excel 2010+) instead of MINIFS/MAXIFS (Excel 2019+ only, #NAME? in Excel 2016).
            # 15 = SMALL, 14 = LARGE, option 6 ignores the #DIV/0! of rows excluded by the condition.
            mn=lambda a:f'MIN({a})' if all_ else f'AGGREGATE(15,6,{a}/({I}={crit}),1)'
            mx=lambda a:f'MAX({a})' if all_ else f'AGGREGATE(14,6,{a}/({I}={crit}),1)'
            n=f'COUNT({R("B")})' if all_ else f'COUNTIF({I},{crit})'
            div=lambda a,b:f'IFERROR({cell(a)}/{cell(b)},"")'
            sd=lambda a,nidx,sidx:f'IF({cell(nidx)}<2,"",SQRT(MAX(0,({ss(a)}-{cell(sidx)}^2/{cell(nidx)})/({cell(nidx)}-1))))'
            sdh=f'IF({cell(5)}<2,"",SQRT(MAX(0,({ss(H)}-{su(H)}^2/{cell(5)})/({cell(5)}-1))))'
            sem=lambda a,b:f'IF({cell(b)}<2,"",{cell(a)}/SQRT({cell(b)}))'
            eligible=f'({F}>0)' if all_ else f'(({F}>0)*({I}={crit}))'
            amin=f'AGGREGATE(15,6,{H}/{eligible},1)'
            amax=f'AGGREGATE(14,6,{H}/{eligible},1)'
            fs=[n,su(D),f'{cell(0)}-{cell(1)}',div(1,0),div(2,0),su(E),f'{cell(0)}-{cell(5)}',div(5,0),su(C),div(8,0),sd(C,0,8),sem(10,0),f'IF({cell(0)}=0,"",{mn(C)})',f'IF({cell(0)}=0,"",{mx(C)})',div(8,1),sd(C,1,8),sem(15,1),su(F),su(G),div(17,8),div(18,8),f'IFERROR({su(H)}/{cell(5)},"")',sdh,sem(22,5),f'IF({cell(5)}=0,"",{amin})',f'IF({cell(5)}=0,"",{amax})',div(17,5),div(18,0),div(5,1)]
            vals=metrics_by[j-12];
            for i,(f,v) in enumerate(zip(fs,vals)):data.write_formula(mr[i],j,'='+f,pct if i in old.PERCENT else integer if i in old.INTEGER else dec,'' if v is None else v)
        # Compact first view: all 29 metrics at left; main plot to the right, no scrolling through raw rows.
        ov.set_column(0,0,53);ov.set_column(1,len(groups),19);ov.set_column(len(groups)+1,len(groups)+1,3)
        if individual:ov.set_column(2,5,20)
        end=max(5,len(groups)+1);banner(ov,0,0,end,'SG ANALYSER TOMADI V10 | RESULTS OVERVIEW')
        ov.merge_range(1,0,1,end,f'{settings.get("Stress induction","Not specified")} | {len(meta)} analyzed images | {len(rows)} cells | {len(names)} conditions | {settings["Engine"]} | {settings["Mode"]}',note);ov.set_row(1,25)
        ov.merge_range(2,0,2,end,('INCOMPLETE INPUTS: '+str(len(errors))+' failed image(s), '+str(settings.get('Unresolved file pairs',0))+' unresolved pair(s). See Run details.' if errors or settings.get('Unresolved file pairs',0) else 'Research prototype: review control images before interpreting results.'),warning);ov.set_row(2,29)
        ov.write_url(3,0,"internal:'SG Analysis'!A1",link,'Cell data + original-style calculations');ov.write_url(3,1,"internal:'Granules'!A1" if individual else "internal:'Figures'!A1",link,'Granules' if individual else 'Figures');
        if not individual:ov.write_url(3,2,"internal:'Comparisons'!A1",link,'All comparisons');
        ov.write_url(3,3,"internal:'Run details'!A1",link,'Quality & settings')
        if individual and show_figures:ov.write_url(3,4,"internal:'Figures'!A1",link,'Figures')
        ov.write_row(5,0,['Measurement']+groups,head);ov.set_row(5,28);ov.freeze_panes(6,1)
        for i,l in enumerate(old.LABELS):
            r=mr[i]+3
            if i in SECTIONS:
                for j in range(len(groups)+1):ov.write_blank(r-1,j,None,section)
                ov.write(r-1,0,SECTIONS[i],section)
            ov.write(r,0,l,label)
            for j,c in enumerate(groups,1):
                val=metrics_by[j-1][i];fmt=pct if i in old.PERCENT else integer if i in old.INTEGER else dec
                ov.write_formula(r,j,f'=IF(ISNUMBER(\'SG Analysis\'!{col(j+11)}{mr[i]+1}),\'SG Analysis\'!{col(j+11)}{mr[i]+1},"")',fmt,'' if val is None else val)
        ov.merge_range(39,0,40,end,'Area = mean of per-cell means among cells with measurable SGs. SD/SEM here are descriptive cell-level values, not biological-replicate inference. Figures and statistical tests reflect the exported run; regenerate after changes.',note)
        if individual and qc and 'Raw engine maxima' in qc[0]:
            ov.merge_range(42,0,42,1,'DETECTION AUDIT | FULL IMAGE TO CELLS',section)
            ov.write_row(43,0,['Measurement','Total'],head)
            audit_keys=[('Raw engine maxima','Raw engine maxima'),('Outside cells','Outside Cellpose cells'),('Excluded border cell','Excluded border cell'),('Intensity/contrast rejected','Intensity / contrast exclusions'),('Shape count rejected','Shape count exclusions'),('Manual removals','Manual removals'),('Manual additions counted','Manual additions counted'),('count','Final cell count (includes additions)')]
            for i,(key,label_) in enumerate(audit_keys,44):
                ov.write(i,0,label_,label);ov.write_number(i,1,sum(int(q.get(key,0)) for q in qc),integer)
            ov.merge_range(53,0,54,max(2,end),'Raw maxima are counted over the entire image. Final counts use accepted Cellpose cells and enabled filters; see Technical_data for each coordinate.',note)
        # Embed publication-style dot plots in workbook; original PNG/PDF remain available.
        figs.set_column(0,11,12);banner(figs,0,0,11,'FIGURES | CONDITION COMPARISONS');figs.merge_range(1,0,1,11,'Figures describe this condition only.' if individual else 'Significance uses confirmed independent biological replicates only. See Comparisons for every pair.',note);figs.set_row(1,30)
        r=3
        for stem,pretty,_,_ in (ENDPOINTS if not individual or show_figures else []):
            p=Path(path).parent/'Graphs'/f'{stem}.png'
            if not p.exists():continue
            figs.merge_range(r,0,r,11,pretty,section);r+=1
            with Image.open(p) as im: width,height=im.size;dpi=im.info.get('dpi',(300,300))[0]
            scale=min(1.,950/(width*96/dpi));figs.insert_image(r,0,str(p),{'x_scale':scale,'y_scale':scale,'object_position':3,'description':pretty})
            if stem=='Mean_SG_area':ov.insert_image(6,len(groups)+2,str(p),{'x_scale':min(scale,.85),'y_scale':min(scale,.85),'object_position':3,'description':pretty})
            r+=math.ceil(height*96/dpi*scale/22)+2
        if individual:
            if not show_figures:figs.hide()
            pairs.hide()
        # All pairwise comparisons even with no independent replicate inference.
        banner(pairs,0,0,11,'COMPARISONS | ALL CONDITION PAIRS');pairs.merge_range(1,0,1,11,'Difference = B − A. Cell means are descriptive. p-values (if available) use replicate means, with the selected multiple-comparison correction.',note);pairs.set_row(1,32)
        lookup={(r[0],r[2],r[3]):r for r in statsrows if r[3] and r[1]!='Not tested'}; notes={r[0]:r[-1] for r in statsrows if r[1]=='Not tested'}; pr=[]
        for stem,pretty,cidx,factor in ENDPOINTS:
            for a,b in itertools.combinations(names,2):
                va=[r[cidx]*factor for r in by[a] if r[cidx] is not None];vb=[r[cidx]*factor for r in by[b] if r[cidx] is not None];ma=float(np.mean(va)) if va else None;mb=float(np.mean(vb)) if vb else None;st=lookup.get((stem,a,b));pr.append([pretty,a,b,len(va),len(vb),ma,mb,mb-ma if ma is not None and mb is not None else None,st[4] if st else None,st[5] if st else None,(st[6] or st[12]) if st else 'Not tested',st[-1] if st else notes.get(stem,'Not tested')])
        rr=table(pairs,3,0,['Endpoint','Condition A','Condition B','Cells A','Cells B','Cell mean A','Cell mean B','Difference B−A','p raw','p adjusted','Significance','Note'],pr,[29,19,19,12,12,15,15,18,14,14,15,55]);pairs.freeze_panes(4,3)
        for k,row in enumerate(pr,4):
            for j in (8,9):write(pairs,k,j,row[j],pval)
        if not pr:pairs.merge_range(rr+1,0,rr+1,11,'Only one condition in this run. Select a parent folder containing multiple conditions for comparisons.',warning);rr+=2
        rr+=2;pairs.merge_range(rr,0,rr,11,'INFERENTIAL TESTS | EXPERIMENT LEVEL',section);srstart=rr+2;rr=table(pairs,rr+1,0,sg_report.STATS_HEAD,statsrows);pairs.set_column(12,12,48);pairs.set_column(13,13,70)
        for i,row in enumerate(statsrows,srstart):
            for j in (4,5,11):write(pairs,i,j,row[j],pval)
            pairs.set_row(i,25)
        rr+=2
        pairs.merge_range(rr,0,rr,11,'BIOLOGICAL REPLICATE SUMMARIES',section);table(pairs,rr+1,0,['Endpoint','Condition','Replicate','Eligible cells','Value'],reprows)
        if hierarchy is not None:
            import sg_experiments
            sg_experiments.write_levels(w,hierarchy,rows)
        for gi,chunk in enumerate(pages([r+list(meta[r[0]]) for r in granules],3),1):
            if gi>1:gr=w.add_worksheet(f'Granules {gi}');gr.hide_gridlines(2);gr.set_default_row(17)
            banner(gr,0,0,8,'GRANULE DATA | INDIVIDUAL DETECTIONS'+('' if gi==1 else f' | PART {gi}'));table(gr,2,0,old.GHEAD+['Condition','Replicate'],chunk,[38,12,12,12,16,16,42,20,20],True);gr.freeze_panes(3,2)
        banner(audit,0,0,7,'RUN DETAILS | QUALITY CONTROL & REPRODUCIBILITY');audit.set_column(0,0,45);audit.set_column(1,1,68);audit.set_column(2,7,20);audit.freeze_panes(3,0)
        audit.merge_range(1,0,1,7,'Input pairing, errors, segmentation comparisons and settings. Control images use the QC filename prefix.',note);audit.set_row(1,30)
        audit.write_row(3,0,['Parameter','Value'],head);audit.set_row(3,28)
        for k,(key,val) in enumerate(settings.items(),4):
            audit.write(k,0,key,text);audit.merge_range(k,1,k,7,str(val),note);audit.set_row(k,32 if len(str(val))>120 else 19)
        rr=4+len(settings)+2
        audit.merge_range(rr,0,rr,7,'IMAGE QUALITY CONTROL',section);rr=table(audit,rr+1,0,list(qc[0]),[list(x.values()) for x in qc]);rr+=2
        audit.merge_range(rr,0,rr,7,'CONSERVATIVE VS WATERSHED',section);rr=table(audit,rr+1,0,['Image','Count both modes','Measured conservative','Measured watershed','Estimated watershed','Eligible multi-peak components'],comparisons);rr+=2
        audit.merge_range(rr,0,rr,7,'INPUT FILE SCAN & ERRORS',section);audit.write_row(rr+1,0,['Type','Message'],head)
        for k,(kind,msg) in enumerate([['ERROR',e] for e in errors]+[['SCAN',l] for l in log],rr+2):
            audit.write(k,0,kind,warning if kind=='ERROR' else text);audit.merge_range(k,1,k,7,msg,note);audit.set_row(k,32 if len(msg)>120 else 20)
