"""Lightweight Tomadi Aurora skin. Static nine-slice raster assets; no GPU or timers."""
import tkinter as tk
from tkinter import ttk, font
from PIL import Image, ImageDraw, ImageTk, ImageColor

BG='#0b1322'; PANEL='#111e30'; FG='#e9f2ff'; ACCENT='#60e2ef'; MUTED='#9aafc7'; BORDER='#29445b'; VIEW='#090f19'

def install(root):
    root.configure(bg=BG)
    family_set=set(font.families(root))
    family=next((f for f in ('Segoe UI Variable','Segoe UI','Inter','Lato','DejaVu Sans') if f in family_set),'TkDefaultFont')
    for key in ('TkDefaultFont','TkTextFont','TkMenuFont','TkHeadingFont','TkCaptionFont','TkSmallCaptionFont'):
        try:font.nametofont(key,root=root).configure(family=family,size=10 if key!='TkSmallCaptionFont' else 9)
        except tk.TclError:pass
    root.option_add('*Menu.background',PANEL);root.option_add('*Menu.foreground',FG);root.option_add('*Menu.activeBackground','#23455c');root.option_add('*Menu.activeForeground',FG)
    root.option_add('*TCombobox*Listbox.background',PANEL);root.option_add('*TCombobox*Listbox.foreground',FG);root.option_add('*TCombobox*Listbox.selectBackground','#225774');root.option_add('*TCombobox*Listbox.selectForeground',FG)
    s=ttk.Style(root);s.theme_use('clam');s.configure('.',background=BG,foreground=FG,fieldbackground=PANEL,bordercolor=BORDER,lightcolor=PANEL,darkcolor=PANEL,selectbackground='#225774',selectforeground=FG,font=(family,10),insertcolor=FG)
    assets=[];root._aurora_assets=assets
    def texture(top,bottom,edge,radius=8,size=(28,23),shadow=False):
        # Supersampled once, then stretched by Tk's nine-slice image element.
        w,h=size;factor=3;W,H=w*factor,h*factor
        im=Image.new('RGBA',(W,H)); mask=Image.new('L',(W,H));md=ImageDraw.Draw(mask)
        box=(factor,factor,W-factor-1,H-factor*(3 if shadow else 1)-1)
        md.rounded_rectangle(box,radius=radius*factor,fill=255)
        if shadow:ImageDraw.Draw(im).rounded_rectangle((factor,3*factor,W-factor-1,H-factor-1),radius=radius*factor,fill='#060b14')
        a=ImageColor.getrgb(top);b=ImageColor.getrgb(bottom);grad=Image.new('RGBA',(W,H));g=ImageDraw.Draw(grad)
        for y in range(H):
            t=y/max(1,H-1);g.line((0,y,W,y),fill=tuple(round(x*(1-t)+z*t) for x,z in zip(a,b))+(255,))
        im.paste(grad,(0,0),mask);d=ImageDraw.Draw(im);d.rounded_rectangle(box,radius=radius*factor,outline=edge,width=factor)
        photo=ImageTk.PhotoImage(im.resize(size,Image.Resampling.LANCZOS),master=root);assets.append(photo);return photo
    def element(name,normal,states=(),border=8,**kwargs):
        s.element_create(name,'image',normal,*states,border=border,sticky='nsew',**kwargs)
    def button(name,accent=False):
        normal=texture('#166276' if accent else '#20354a','#103c54' if accent else '#142235','#4bc9da' if accent else '#36536d',shadow=True)
        active=texture('#247d91' if accent else '#2a4860','#145a71' if accent else '#1a3148','#85f4fc' if accent else '#5b9ab2',shadow=True)
        pressed=texture('#124153' if accent else '#122134','#0c3042' if accent else '#102033','#55c6d6',shadow=False)
        disabled=texture('#172635','#152331','#25384a',shadow=False)
        focus=texture('#1d4f64' if accent else '#20354a','#103c54' if accent else '#142235','#8cebf4',shadow=True)
        el=name+'.AuroraBorder';element(el,normal,[('disabled',disabled),('pressed',pressed),('active',active),('focus',focus)])
        s.layout(name,[(el,{'sticky':'nswe','children':[('Button.padding',{'sticky':'nswe','children':[('Button.label',{'sticky':'nswe'})]})]})])
        s.configure(name,padding=(8,3),font=(family,10,'bold' if accent else 'normal'),foreground=FG,anchor='center');s.map(name,foreground=[('disabled','#698098'),('active','#ffffff')])
    button('TButton');button('Accent.TButton',True)
    # Rounded inputs with native editable text, arrow controls and keyboard bindings.
    normal=texture('#152439','#111c2c',BORDER,radius=7,size=(24,21));focus=texture('#172c40','#122338',ACCENT,radius=7,size=(24,21))
    element('Aurora.field',normal,[('focus',focus)],border=7)
    for typ,old in [('TEntry','Entry.field'),('TSpinbox','Spinbox.field'),('TCombobox','Combobox.field')]:
        def swap(layout):
            return [('Aurora.field' if k==old else k,{**opts,**({'children':swap(opts['children'])} if 'children' in opts else {})}) for k,opts in layout]
        # The default combobox arrow has its own hit target; keep it functional.
        if typ=='TCombobox':
            s.layout(typ,[('Aurora.field',{'sticky':'nswe','children':[('Combobox.downarrow',{'side':'right','sticky':'ns'}),('Combobox.padding',{'sticky':'nswe','children':[('Combobox.textarea',{'sticky':'nswe'})]})]})])
        else:s.layout(typ,swap(s.layout(typ)))
        s.configure(typ,padding=(5,2),arrowsize=13,arrowcolor=ACCENT,background=PANEL,fieldbackground=PANEL,foreground=FG)
        s.map(typ,fieldbackground=[('readonly',PANEL)],foreground=[('readonly',FG)],arrowcolor=[('disabled',MUTED),('active','#a5faff')])
    tab=texture('#18273b','#121f31','#263c54',radius=7,size=(24,22));sel=texture('#18465a','#142d42','#55c8d8',radius=7,size=(24,22));hover=texture('#243b50','#17293c','#44718a',radius=7,size=(24,22))
    element('Aurora.tab',tab,[('selected',sel),('active',hover)],border=7)
    s.layout('TNotebook.Tab',[('Aurora.tab',{'sticky':'nswe','children':[('Notebook.padding',{'sticky':'nswe','children':[('Notebook.label',{'sticky':'nswe'})]})]})]);s.configure('TNotebook',background=BG,borderwidth=0,tabmargins=(0,0,0,5));s.configure('TNotebook.Tab',padding=(7,4),font=(family,10));s.map('TNotebook.Tab',foreground=[('selected','#a2f9ff'),('!selected',MUTED)])
    def check(on,focus=False):
        im=Image.new('RGBA',(48,48));d=ImageDraw.Draw(im);d.rounded_rectangle((3,3,44,44),radius=11,fill='#175a68' if on else '#132235',outline=ACCENT if on or focus else '#49617a',width=3)
        if on:d.line((13,25,21,33,36,16),fill='#e8fdff',width=5,joint='curve')
        p=ImageTk.PhotoImage(im.resize((16,16),Image.Resampling.LANCZOS),master=root);assets.append(p);return p
    s.element_create('Aurora.check','image',check(False),('selected',check(True)),('focus',check(False,True)))
    s.layout('TCheckbutton',[('Checkbutton.padding',{'sticky':'nswe','children':[('Aurora.check',{'side':'left','sticky':''}),('Checkbutton.label',{'side':'left','sticky':'w'})]})]);s.configure('TCheckbutton',padding=(1,1),background=BG,foreground=FG);s.map('TCheckbutton',foreground=[('active',ACCENT),('disabled',MUTED)],background=[('active',BG)])
    frame=texture('#122135','#0e1929','#2e4a60',radius=12,size=(44,44));element('Aurora.frame',frame,border=14)
    s.layout('Viewport.TFrame',[('Aurora.frame',{'sticky':'nswe'})]);s.configure('Viewport.TFrame',background=BG)
    s.configure('Header.TLabel',foreground=FG,font=(family,19,'bold'));s.configure('Subtle.TLabel',foreground=MUTED,font=(family,9));s.configure('Metric.TLabel',foreground=ACCENT,font=(family,11,'bold'));s.configure('Section.TLabel',foreground=ACCENT,font=(family,10,'bold'));s.configure('Brand.TLabel',foreground=ACCENT,font=(family,16,'bold'))
    s.configure('Vertical.TScrollbar',background='#29455b',troughcolor=BG,arrowcolor=MUTED,bordercolor=BG,lightcolor='#29455b',darkcolor='#29455b',arrowsize=10);s.map('Vertical.TScrollbar',background=[('active','#478ca2')])
    return s,family
