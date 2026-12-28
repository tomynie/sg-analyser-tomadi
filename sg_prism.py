"""Prism export (V10.3): a .pzfx for GraphPad Prism 8.0.1, laid out like the lab file (11.09.26 Heat Shock.pzfx).

  * exactly two data tables, "Mean SG/cell" and "Mean SG area": one column per condition on one line (Control
    first, plain names), one value per cell, cells in the order of the images;
  * the Info sheet (Project info fields of the lab file) carries the Results of the lab analysis
    (Mixed-effects analysis + Dunnett vs Control), computed by Tomadi with the same numbers as Prism (sg_labstats);
  * Prism_Results_<run>.xlsx: the 2 tables, the 2 Results and the 2 graphs with their stars.
Prism's own analysis and graph objects are stored by Prism in a proprietary binary block and cannot be written
here; the steps to rebuild them in Prism are in the Info sheet.
"""
from pathlib import Path
import datetime, math
import xml.etree.ElementTree as ET
from collections import defaultdict
import numpy as np
import xlsxwriter
import sg_workbook
from sg_workbook import ENDPOINTS

NS='http://graphpad.com/prism/Prism.htm'
VERSION='Tomadi V10'
# Names of the two data tables of the lab's Prism file.
TITLE={'SG_count_per_cell':'Mean SG/cell','Mean_SG_area':'Mean SG area','SG_positive_percent':'SG-positive cells (%)'}


def _finite(v):
    return v is not None and isinstance(v,(int,float)) and math.isfinite(v)


def descriptive(by,names,col,factor):
    """Dots of the 'Cells / images' figure: one value per cell (per image for SG-positive %). Missing areas excluded."""
    if col==3:
        out={}
        for c in names:
            im=defaultdict(list)
            for r in by[c]:im[r[0]].append(r[col]*factor)
            out[c]=[float(np.mean(v)) for v in im.values()]
        return out
    return {c:[float(r[col]*factor) for r in by[c] if r[col] is not None] for c in names}


def build_tables(names,by,reps=None,stats=None,matched=False,levels=None,plot_level='Cells / images'):
    """V10.3: only the two tables of the lab Prism file, every condition on one line (Control first), one value
    per cell, in the order of the images and of the cells. Returns (tables, lab results per table).
    Pure function: tested without Prism."""
    import sg_labstats
    tables=[];results=[]
    for stem in ('SG_count_per_cell','Mean_SG_area'):
        _,label,col,factor=next(e for e in ENDPOINTS if e[0]==stem)
        cells=descriptive(by,names,col,factor)
        ordered=[c for c in names if c.casefold()=='control']+[c for c in names if c.casefold()!='control']
        tables.append((TITLE[stem],'columns',{c:cells[c] for c in ordered}))
        results.append(sg_labstats.analyse({c:cells[c] for c in ordered},TITLE[stem]))
    return tables,results


def results_text(results):
    """The Results of the lab Prism analysis, as plain text (Info sheet of the .pzfx)."""
    out=[]
    for res in results:
        import sg_labstats
        for section,rows in sg_labstats.result_lines(res):
            out.append(section.upper())
            for title,values in rows:
                if title or values:out.append(('  '+title.strip()+(': ' if values else '')+'  |  '.join(values)).rstrip())
            out.append('')
    return out


def info_notes(runid,method,settings,experiment,results):
    s=settings or {}
    setting=lambda k,d='':str(s.get(k,d))
    out=[f'{VERSION} | run {runid} | stress induction: {method}.',
         'TABLES: "Mean SG/cell" and "Mean SG area", laid out like the lab Prism file: one column per condition, Control first, '
         'one value per cell (cells in the order of the images). Cells without granules have no SG area: blank, not zero.',
         'RESULTS: the analysis of the lab Prism file, computed by Tomadi with the same numbers as Prism 8 '
         '(Mixed-effects analysis, matching across rows, no sphericity, Geisser-Greenhouse; Dunnett vs Control). '
         'To get the native Prism sheets: select a table, Analyze > One-way ANOVA (and mixed-effects), "Each row represents matched data", '
         'no sphericity, Multiple comparisons: compare every mean with Control (Dunnett). Graphs: New Graph > Column > Scatter dot plot.',
         'CAUTION: matching across rows pairs row 1 of Control with row 1 of the other condition although they are different cells, '
         'and cells are not independent biological replicates (discuss with your supervisor). The biological-experiment tests are in the comparison workbook.',
         'The same Results and the two graphs with their stars are in Prism_Results_'+runid+'.xlsx (and Graphs).','',
         *results_text(results),
         'SETTINGS: engine '+setting('Engine')+', prominence '+setting('prominence')+', area threshold '+setting('threshold')
         +', size mode '+setting('Mode')+', calibration '+(setting('pixel_um') if s.get('pixel_um') else 'from TIFF')+'.']
    return '\n'.join(out)


def _is_date(s):
    try:datetime.date.fromisoformat(s);return True
    except ValueError:return False


def write_pzfx(path,runid,method,tables,notes,settings=None):
    root=ET.Element('GraphPadPrismFile',{'xmlns':NS,'PrismXMLVersion':'5.00'})
    created=ET.SubElement(root,'Created');ET.SubElement(created,'OriginalVersion',{'CreatedByProgram':'SG Analyser Tomadi','CreatedByVersion':'9.0','Login':'','DateTime':datetime.datetime.now().astimezone().isoformat(timespec='seconds')})
    info_seq=ET.SubElement(root,'InfoSequence');ET.SubElement(info_seq,'Ref',ID='Info0',Selected='1');info=ET.SubElement(root,'Info',ID='Info0');ET.SubElement(info,'Title').text=VERSION+' | '+method
    ET.SubElement(info,'Notes').text=notes
    s=settings or {}
    date=next((datetime.date.fromisoformat(runid[:10]).strftime('%d/%m/%Y') for _ in [0] if _is_date(runid[:10])),runid[:10])
    for key,value in [('Experiment Date',date),('Experiment ID',runid),('Notebook ID',''),('Project','XULAB / '+VERSION),
                      ('Experimenter',''),('Protocol',method),
                      ('Engine',str(s.get('Engine',''))),('Prominence',str(s.get('prominence',''))),('Area threshold',str(s.get('threshold',''))),('Size mode',str(s.get('Mode','')))]:
        constant=ET.SubElement(info,'Constant');ET.SubElement(constant,'Name').text=key;ET.SubElement(constant,'Value').text=value
    seq=ET.SubElement(root,'TableSequence')
    for i in range(len(tables)):
        attrs={'ID':f'Table{i}'}
        if i==0:attrs['Selected']='1'
        ET.SubElement(seq,'Ref',attrs)
    for i,(name,kind,payload) in enumerate(tables):
        t=ET.SubElement(root,'Table',{'ID':f'Table{i}','XFormat':'none','TableType':'OneWay','EVFormat':'AsteriskAfterNumber'});ET.SubElement(t,'Title').text=name
        if kind=='rows':
            row_titles,values=payload
            rt=ET.SubElement(t,'RowTitlesColumn',Width='190');sub=ET.SubElement(rt,'Subcolumn')
            for e in row_titles:ET.SubElement(sub,'d').text=str(e)
        else:values=payload
        n=max((len(v) for v in values.values()),default=0)
        for c,v in values.items():
            y=ET.SubElement(t,'YColumn',Width='130',Decimals='4',Subcolumns='1');ET.SubElement(y,'Title').text=c;sub=ET.SubElement(y,'Subcolumn')
            for k in range(n):
                d=ET.SubElement(sub,'d')
                if k<len(v) and _finite(v[k]):d.text=format(v[k],'.15g')
    ET.ElementTree(root).write(path,encoding='UTF-8',xml_declaration=True)


def export(out,runid,method,names,by,reps,stats,used,matched=False,hierarchy=None,experiment=None,settings=None):
    out=Path(out)/'Prism';out.mkdir(exist_ok=False)
    tables,results=build_tables(names,by)
    write_pzfx(out/f'Tomadi_Prism_{runid}.pzfx',runid,method,tables,info_notes(runid,method,settings,experiment,results),settings)
    lab=lab_prism(out,runid,tables)
    results_workbook(out/f'Prism_Results_{runid}.xlsx',runid,method,tables,results,Path(out).parent/'Graphs',lab)
    excel_fallback(out,runid,method,names,by,reps,stats,matched)
    return out


def lab_prism(out,runid,tables):
    """V10.3: the lab's own Prism file (analyses and graphs included) with Tomadi's values in its two tables
    (sg_pzf). Written only when the number of conditions matches its columns. Returns a line for the Read me."""
    import sg_pzf
    if not sg_pzf.TEMPLATE.exists():return 'Lab Prism file: not written (template missing).'
    if len(tables[0][2])<2:return 'Lab Prism file: not written (only one condition).'
    name=f'Lab_Prism_{runid}.pzfx'
    why=sg_pzf.write(Path(out)/name,{t:cols for t,_,cols in tables})
    if why:return f'Lab Prism file: not written ({why}).'
    return (f'Lab Prism file: Prism/{name} = the lab Prism file with these values. Open it in Prism: the analyses and the '
            'two graphs are recomputed from the new values (check that N in Descriptive statistics matches the Data sheets).')


def results_workbook(path,runid,method,tables,results,graphs,lab=None):
    """Prism-like workbook: the 2 data tables, the 2 Results (tabular results, multiple comparisons, descriptive
    statistics) and the 2 graphs with their stars."""
    import sg_labstats
    with xlsxwriter.Workbook(str(path),{'strings_to_formulas':False,'strings_to_urls':False,'strings_to_numbers':False}) as w:
        title=w.add_format({'bold':True,'font_size':14,'font_color':'#0b5f8a'})
        head=w.add_format({'bold':True,'bg_color':'#dfeaf3','border':1,'border_color':'#b7c9d9'})
        cell=w.add_format({'border':1,'border_color':'#d9e2ea'})
        key=w.add_format({'bold':True})
        note=w.add_format({'italic':True,'font_color':'#666666','text_wrap':True,'valign':'top'})
        num=w.add_format({'num_format':'0.000','border':1,'border_color':'#d9e2ea'})
        for (name,_,cols),res in zip(tables,results):
            short=name.replace('/','-')
            sh=w.add_worksheet(('Data '+short)[:31]);sh.write(0,0,name,title)
            sh.write_row(1,0,list(cols),head);sh.set_column(0,len(cols),14);sh.freeze_panes(2,0)
            for j,v in enumerate(cols.values()):
                for k,x in enumerate(v,2):
                    if x is not None and math.isfinite(x):sh.write_number(k,j,x,num)
            sh=w.add_worksheet(('Results '+short)[:31]);sh.set_column(0,0,46);sh.set_column(1,8,20);r=0
            for section,rows in sg_labstats.result_lines(res):
                sh.write(r,0,section,title);r+=1
                for label,values in rows:
                    fmt=head if values and label in ('',"Dunnett's multiple comparisons test",'Test details','Fixed effect (type III)','Random effects') else cell
                    sh.write(r,0,label,key if label and not label.startswith(' ') else cell)
                    for j,v in enumerate(values,1):sh.write(r,j,v,fmt)
                    r+=1
                r+=1
            sh.write(r,0,'Same analysis and numbers as the lab Prism file (Prism 8: mixed-effects + Dunnett). Caution: matching across '
                         'rows pairs different cells; cells are not independent biological replicates.',note);sh.set_row(r,48)
            stem='SG_count_per_cell' if name=='Mean SG/cell' else 'Mean_SG_area'
            sh=w.add_worksheet(('Graph '+short)[:31]);sh.write(0,0,name,title)
            png=Path(graphs)/f'{stem}.png'
            if png.exists():sh.insert_image(2,0,str(png),{'x_scale':.33,'y_scale':.33,'object_position':3})
            else:sh.write(2,0,'Graph not written (see Graphs).',note)
        sh=w.add_worksheet('Read me');sh.set_column(0,0,120)
        for i,line in enumerate([f'Tomadi run {runid} | {method}','Data: the two tables of the Prism file (one value per cell, Control first).',
                                 'Results: what Prism shows for the lab analysis (mixed-effects + Dunnett vs Control), computed by Tomadi.',
                                 'Graphs: the two Tomadi figures with the stars of these Results (PNG, PDF and SVG in the Graphs folder).']
                                +([lab] if lab else [])):
            sh.write(i,0,line,key if i==0 else None)


def excel_fallback(out,runid,method,names,by,reps,stats,matched):
    """V7/V8 Excel import workbook, unchanged apart from the version banner (regression-tested)."""
    tables=[]
    for stem,label,col,factor in ENDPOINTS:
        vals=descriptive(by,names,col,factor)
        tables.append((label+(' | images (descriptive)' if col==3 else ' | cells (descriptive)'),vals))
        rv={c:[float(r[4]) for r in reps if r[0]==stem and r[1]==c] for c in names}
        if matched:
            ids=sorted({r[2] for r in reps if r[0]==stem}); index={(r[1],r[2]):float(r[4]) for r in reps if r[0]==stem}
            if ids:tables.append((label+' | matched experiments',{'Experiment ID':ids,**{c:[index.get((c,e)) for e in ids] for c in names}}))
        elif any(rv.values()):tables.append((label+' | biological experiments',rv))
    # Wide column layout is a reliable alternative for copy/paste or import.
    with xlsxwriter.Workbook(str(out/f'Prism_Import_{runid}.xlsx'),{'strings_to_formulas':False,'strings_to_urls':False}) as w:
        head=w.add_format({'bold':True,'bg_color':'#087D74','font_color':'white','text_wrap':True});note=w.add_format({'text_wrap':True,'valign':'vcenter'});dec=w.add_format({'num_format':'0.000000'})
        guide=w.add_worksheet('Read me');guide.set_column(0,0,110);guide.write(0,0,'GRAPH PAD PRISM | TOMADI V10',head)
        for i,line in enumerate(['Open the .pzfx in Prism (data tables only; native graph/analysis objects are not prebuilt). Alternatively create a Column table in Prism and copy the matching worksheet into it.','Cell-level and image-level tables are descriptive. Do not treat cells as independent biological replicates. Use replicate tables only after verifying the experimental design and independence.','For a dot plot: select a Column scatter plot; select the mean and SEM and adjust axes in Prism. For inference, choose an appropriate test and multiple comparisons against Control. Existing adjusted p-values are in the comparison tab.','Empty values remain blank. Missing areas are not zero. Do not use the descriptive data tables to calculate p-values as though individual cells were independent.','Run: '+runid+' | '+method],1):guide.write(i,0,line,note);guide.set_row(i,42)
        for i,(name,values) in enumerate(tables,1):
            sh=w.add_worksheet(f'{i:02d} '+name.replace('/','-').replace('(','').replace(')','')[:27]);sh.write_row(0,0,list(values),head);sh.freeze_panes(1,0);sh.set_column(0,max(0,len(values)-1),20,dec)
            sg_workbook.check_rows(sh.name,max((len(v) for v in values.values()),default=0))
            for j,v in enumerate(values.values()):
                for k,val in enumerate(v,1):
                    if isinstance(val,str):sh.write_string(k,j,val)
                    elif val is not None and math.isfinite(val):sh.write_number(k,j,val,dec)
        st=w.add_worksheet('Adjusted comparisons');import sg_report;st.write_row(0,0,sg_report.STATS_HEAD,head);st.set_column(0,11,18);st.set_column(12,12,48);st.set_column(13,13,85);st.freeze_panes(1,0)
        sg_workbook.check_rows(st.name,len(stats))
        for i,row in enumerate(stats,1):st.write_row(i,0,row)
