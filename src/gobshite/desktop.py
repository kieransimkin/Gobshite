"""Gobshite creative workbench. Tk widgets stay on the GUI thread."""
from __future__ import annotations

import json
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .backends import DEFAULT_MODEL
from .models import MODELS
from .prosody import load_pronunciations
from .regions import profiles
from .style import AUTHENTICITY, ERAS, REGISTERS, TECHNIQUES, Style
from .workbench import ModelSettings, Session, queue_for_review, select_export


class Desktop:
    def __init__(self, root, *, session=None, fixture=False):
        self.root = root
        self.session = session or Session()
        self.fixture = fixture
        self.pending = Queue()
        self.busy = False
        self.result = None
        self.style_vars = {}
        self.dialect_labels = {p['label']: key for key, p in profiles().items()}
        self.dialect_keys = {v: k for k, v in self.dialect_labels.items()}
        self.settings = {k: tk.StringVar(value=v) for k, v in {'model': DEFAULT_MODEL, 'revision': '', 'adapter': '', 'max_tokens': '1024', 'seed': '42'}.items()}
        self.quantize = tk.BooleanVar(value=True)
        self.download = tk.BooleanVar(value=False)
        self.lyrics = tk.BooleanVar(value=False)
        self.count = tk.StringVar(value='3')
        self.status = tk.StringVar(value='Ready · choose a cached model; no model loaded')
        self.model_state = tk.StringVar(value='Fixture backend · no trained model' if fixture else 'Local only · offline by default')
        self.verdict = tk.StringVar(value='No result yet')
        self.selection = tk.StringVar()
        self._build()
        self.set_style(Style())
        self.root.protocol('WM_DELETE_WINDOW', self.close)

    def _build(self):
        root = self.root
        root.title('Gobshite · Creative workbench')
        root.geometry('1350x880'); root.minsize(1080, 760)
        root.configure(bg='#f3f1ed')
        theme = ttk.Style(root)
        if 'clam' in theme.theme_names(): theme.theme_use('clam')
        theme.configure('.', background='#f3f1ed', foreground='#182322', font=('TkDefaultFont', 10))
        theme.configure('Title.TLabel', foreground='#173f38', font=('TkDefaultFont', 24, 'bold'))
        theme.configure('Heading.TLabel', foreground='#173f38', font=('TkDefaultFont', 11, 'bold'))
        theme.configure('Muted.TLabel', foreground='#53635e')
        theme.configure('Action.TButton', background='#245b4b', foreground='white', padding=7)
        theme.map('Action.TButton', background=[('active', '#376e5c'), ('disabled', '#879e95')], foreground=[('active', 'white')])
        theme.configure('TButton', padding=4)
        outer = ttk.Frame(root, padding=(18, 12)); outer.pack(fill='both', expand=True)
        top = ttk.Frame(outer); top.pack(fill='x')
        ttk.Label(top, text='GOBSHITE', style='Title.TLabel').pack(side='left')
        ttk.Label(top, text=' /  Creative workbench', style='Heading.TLabel').pack(side='left', padx=8)
        ttk.Label(top, textvariable=self.model_state, style='Muted.TLabel').pack(side='right')
        ttk.Label(outer, text='Sound stupid. Stay faithful to the source.', style='Muted.TLabel').pack(anchor='w', pady=(0, 9))
        priority = ttk.Frame(outer); priority.pack(fill='x', pady=(0, 8))
        ttk.Label(priority, text='Quick voices', style='Heading.TLabel').pack(side='left', padx=(0, 8))
        for label, key, era in [('Brighton town-boy', 'brighton-town-boy', 'contemporary'), ('East End Cockney', 'east-end-cockney', 'contemporary'), ('Scouse', 'scouse', 'contemporary'), ('Shakespearean', 'general-british', 'shakespearean')]:
            ttk.Button(priority, text=label, command=lambda k=key, e=era: self.preset(k, e)).pack(side='left', padx=3)
        ttk.Button(priority, text='Shakespearean × Brighton', command=self.fusion).pack(side='left', padx=3)
        ttk.Button(priority, text='Load style…', command=self.load_style).pack(side='right', padx=3)
        ttk.Button(priority, text='Save style…', command=self.save_style).pack(side='right', padx=3)
        body = ttk.Panedwindow(outer, orient='horizontal'); body.pack(fill='both', expand=True)
        controls = ttk.Frame(body, padding=(0, 0, 10, 0)); body.add(controls, weight=0)
        work = ttk.Frame(body, padding=(8, 0, 0, 0)); body.add(work, weight=1)
        notebook = self.notebook = ttk.Notebook(controls); notebook.pack(fill='both', expand=True)
        style_page = ttk.Frame(notebook, padding=9); model_page = ttk.Frame(notebook, padding=9); lyric_page = ttk.Frame(notebook, padding=9)
        notebook.add(style_page, text='Voice & humour'); notebook.add(model_page, text='Model'); notebook.add(lyric_page, text='Structure')
        for name, label, choices in [('dialect','Dialect', list(self.dialect_labels)), ('era','Historical era', list(ERAS)), ('register','Register', list(REGISTERS)), ('authenticity','Authenticity', list(AUTHENTICITY)), ('fusion_dialect','Fusion dialect', ['(none)', *self.dialect_labels]), ('fusion_era','Fusion era', ['(none)', *ERAS])]:
            var = self.style_vars[name] = tk.StringVar()
            row = ttk.Frame(style_page); row.pack(fill='x', pady=2)
            ttk.Label(row, text=label, width=13).pack(side='left')
            ttk.Combobox(row, textvariable=var, values=choices, state='readonly', width=26).pack(side='right', fill='x', expand=True)
        row = ttk.Frame(style_page); row.pack(fill='x', pady=(3, 8))
        ttk.Label(row, text='Year (optional)', width=13).pack(side='left')
        self.style_vars['year'] = tk.StringVar()
        ttk.Entry(row, textvariable=self.style_vars['year'], width=10).pack(side='left', fill='x', expand=True)
        ttk.Separator(style_page).pack(fill='x', pady=4)
        ttk.Label(style_page, text='Comedy controls  /  0–100', style='Heading.TLabel').pack(anchor='w', pady=(1, 4))
        # Classic Tk Scale has integer steps and visible values without custom callback state.
        sliders = ttk.Frame(style_page); sliders.pack(fill='x'); sliders.columnconfigure((0, 1), weight=1)
        for i, name in enumerate(TECHNIQUES):
            var = self.style_vars[name] = tk.IntVar()
            scale = tk.Scale(sliders, from_=0, to=100, orient='horizontal', resolution=1, variable=var,
                             label=name.replace('_',' ').capitalize(), length=145, highlightthickness=0,
                             background='#f3f1ed', foreground='#182322', activebackground='#245b4b', troughcolor='#d6dfd7', sliderlength=15, font=('TkDefaultFont', 9))
            scale.grid(row=i//2, column=i%2, sticky='ew', padx=3, pady=1)
        ttk.Label(style_page, text='Dialect strength is independent of stupidity.\nFusion is creative, not historical authentication.', wraplength=340, style='Muted.TLabel').pack(anchor='w', pady=(8, 0))
        ttk.Label(model_page, text='LOCAL MODEL', style='Heading.TLabel').pack(anchor='w')
        ttk.Label(model_page, text='Model ID or local directory').pack(anchor='w', pady=(5, 0))
        ttk.Combobox(model_page, textvariable=self.settings['model'], values=[m['id'] for m in MODELS if m['status']!='not-supported'], width=36).pack(fill='x')
        ttk.Button(model_page, text='Browse local model…', command=self.choose_model).pack(anchor='w', pady=4)
        for name, label in [('revision','Pinned revision (optional for base)'), ('adapter','Adapter / completed training run'), ('max_tokens','Maximum new tokens'), ('seed','Random seed')]:
            ttk.Label(model_page, text=label).pack(anchor='w', pady=(6, 0))
            ttk.Entry(model_page, textvariable=self.settings[name]).pack(fill='x')
            if name == 'adapter': ttk.Button(model_page, text='Browse adapter…', command=self.choose_adapter).pack(anchor='w', pady=3)
        ttk.Button(model_page, text='Select verified Gobshite export…', command=self.choose_export).pack(fill='x', pady=8)
        ttk.Checkbutton(model_page, text='CUDA 4-bit quantization', variable=self.quantize).pack(anchor='w')
        ttk.Checkbutton(model_page, text='Permit explicit model downloads', variable=self.download).pack(anchor='w')
        ttk.Button(model_page, text='Unload model', command=self.unload).pack(anchor='w', pady=7)
        ttk.Label(model_page, text='FLAN-T5 requires 4-bit disabled. GPU and model availability must be qualified separately. The first run loads the selected model; subsequent runs reuse it.', wraplength=345, style='Muted.TLabel').pack(anchor='w', pady=5)
        ttk.Label(lyric_page, text='PRESERVE THE SOURCE', style='Heading.TLabel').pack(anchor='w')
        self.structure_checks = []
        for name, label in [('preserve_structure','Paragraphs, lists and headings'), ('preserve_lines','Line layout'), ('preserve_rhyme_scheme','Rhyme scheme (review required)'), ('preserve_syllables','Syllable counts (review required)')]:
            var = self.style_vars[name] = tk.BooleanVar()
            check = ttk.Checkbutton(lyric_page, text=label, variable=var); check.pack(anchor='w', pady=4); self.structure_checks.append(check)
        ttk.Checkbutton(lyric_page, text='Lyric / rap mode (all structure checks)', variable=self.lyrics).pack(anchor='w', pady=8)
        self.lyrics.trace_add('write', self.lyric_mode_changed)
        ttk.Label(lyric_page, text='Protected terms · one exact term per line').pack(anchor='w')
        self.terms = tk.Text(lyric_page, height=5, width=33, font=('TkDefaultFont', 10), wrap='word'); self.terms.pack(fill='x', pady=3)
        ttk.Button(lyric_page, text='Load pronunciation annotations…', command=self.choose_dictionary).pack(anchor='w', pady=7)
        ttk.Label(lyric_page, text='Unknown words use spelling-based syllable estimates. Rhyme and stress comparisons require supplied annotations; always review the performed lyrics.', wraplength=340, style='Muted.TLabel').pack(anchor='w')
        action = ttk.Frame(work); action.pack(fill='x', pady=(0, 6))
        ttk.Label(action, text='Alternatives').pack(side='left')
        ttk.Spinbox(action, from_=1, to=8, textvariable=self.count, width=4).pack(side='left', padx=6)
        ttk.Checkbutton(action, text='Lyrics / rap', variable=self.lyrics).pack(side='left', padx=4)
        self.go = ttk.Button(action, text='Gobshite it!', style='Action.TButton', command=self.generate); self.go.pack(side='right')
        panes = ttk.Panedwindow(work, orient='horizontal'); panes.pack(fill='both', expand=True)
        left, right = ttk.Frame(panes, padding=(0,0,6,0)), ttk.Frame(panes, padding=(6,0,0,0))
        panes.add(left, weight=1); panes.add(right, weight=1)
        head = ttk.Frame(left); head.pack(fill='x'); ttk.Label(head, text='SOURCE', style='Heading.TLabel').pack(side='left')
        ttk.Button(head, text='Open…', command=self.open_source).pack(side='right')
        self.source = self.text(left)
        head = ttk.Frame(right); head.pack(fill='x'); ttk.Label(head, text='REWRITE', style='Heading.TLabel').pack(side='left')
        self.options = ttk.Combobox(head, textvariable=self.selection, values=[], state='readonly', width=17); self.options.pack(side='right'); self.options.bind('<<ComboboxSelected>>', lambda _: self.show_result())
        self.output = self.text(right); self.output.configure(state='disabled')
        ttk.Label(work, textvariable=self.verdict, style='Heading.TLabel', wraplength=850).pack(anchor='w', pady=(6, 1))
        self.diagnostics = tk.Text(work, height=8, wrap='word', background='#e5eae4', foreground='#253a35', relief='flat', font=('TkDefaultFont', 10), padx=7, pady=6, state='disabled'); self.diagnostics.pack(fill='x', pady=4)
        buttons = ttk.Frame(work); buttons.pack(fill='x')
        self.snapshot_btn = ttk.Button(buttons, text='View captured source…', command=self.view_snapshot, state='disabled'); self.snapshot_btn.pack(side='left', padx=2)
        self.copy_btn = ttk.Button(buttons, text='Copy rewrite', command=self.copy_output, state='disabled'); self.copy_btn.pack(side='left', padx=2)
        self.save_btn = ttk.Button(buttons, text='Save rewrite…', command=self.save_output, state='disabled'); self.save_btn.pack(side='left', padx=2)
        self.queue_btn = ttk.Button(buttons, text='Queue for review…', command=self.queue_review, state='disabled'); self.queue_btn.pack(side='right', padx=2)
        ttk.Label(outer, textvariable=self.status, wraplength=1280, style='Muted.TLabel').pack(fill='x', pady=(8, 0))

    def text(self, parent):
        frame = ttk.Frame(parent); frame.pack(fill='both', expand=True, pady=4)
        text = tk.Text(frame, wrap='word', width=30, height=14, undo=True, font=('TkDefaultFont', 12), background='#fffefa', foreground='#182322', padx=9, pady=9, relief='flat')
        scroll = ttk.Scrollbar(frame, command=text.yview); text.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y'); text.pack(side='left', fill='both', expand=True)
        return text

    def lyric_mode_changed(self, *_args):
        if self.lyrics.get():
            self.before_lyrics = [self.style_vars[name].get() for name in ('preserve_structure', 'preserve_lines', 'preserve_rhyme_scheme', 'preserve_syllables')]
            for name, check in zip(('preserve_structure', 'preserve_lines', 'preserve_rhyme_scheme', 'preserve_syllables'), self.structure_checks):
                self.style_vars[name].set(True); check.state(['disabled'])
        else:
            for name, check, old in zip(('preserve_structure', 'preserve_lines', 'preserve_rhyme_scheme', 'preserve_syllables'), self.structure_checks, getattr(self, 'before_lyrics', [True, True, False, False])):
                self.style_vars[name].set(old); check.state(['!disabled'])

    def set_style(self, style):
        if self.lyrics.get(): self.lyrics.set(False)
        data = style.to_dict()
        for name, var in self.style_vars.items():
            value = data[name]
            if name in ('dialect','fusion_dialect'): value = self.dialect_keys[value] if value else '(none)'
            elif name == 'fusion_era': value = value or '(none)'
            elif name == 'year': value = '' if value is None else str(value)
            var.set(value)
        self.terms.delete('1.0','end'); self.terms.insert('1.0','\n'.join(style.protected_terms))

    def get_style(self):
        data = {k: v.get() for k, v in self.style_vars.items()}
        for name in ('dialect','fusion_dialect'): data[name] = self.dialect_labels.get(data[name])
        data['fusion_era'] = None if data['fusion_era']=='(none)' else data['fusion_era']
        data['year'] = int(data['year']) if data['year'].strip() else None
        data['protected_terms'] = tuple(x for x in self.terms.get('1.0','end-1c').splitlines() if x.strip())
        return Style.from_dict(data)

    def preset(self, dialect, era):
        self.style_vars['dialect'].set(self.dialect_keys[dialect]); self.style_vars['era'].set(era)
        self.style_vars['year'].set(''); self.style_vars['authenticity'].set('period-inspired')
        self.style_vars['fusion_dialect'].set('(none)'); self.style_vars['fusion_era'].set('(none)')

    def fusion(self):
        self.preset('brighton-town-boy','contemporary'); self.style_vars['authenticity'].set('fusion'); self.style_vars['fusion_era'].set('shakespearean')

    def model_settings(self):
        data = {k: v.get().strip() for k,v in self.settings.items()}
        for k in ('revision','adapter'): data[k] = data[k] or None
        for k in ('max_tokens','seed'): data[k] = int(data[k])
        return ModelSettings(**data, quantize=self.quantize.get(), download=self.download.get())

    def guard(self, action):
        try: return action()
        except Exception as exc: messagebox.showerror('Gobshite', str(exc), parent=self.root)

    def load_style(self):
        path = filedialog.askopenfilename(filetypes=[('JSON profile','*.json')]);
        if path: self.guard(lambda: self.set_style(Style.from_dict(json.loads(Path(path).read_text(encoding='utf-8-sig')))))

    def save_style(self):
        path = filedialog.asksaveasfilename(defaultextension='.json', filetypes=[('JSON profile','*.json')]);
        if path: self.guard(lambda: Path(path).write_text(json.dumps(self.get_style().to_dict(), ensure_ascii=False, indent=2)+'\n', encoding='utf-8'))

    def choose_model(self):
        path = filedialog.askdirectory();
        if path:
            self.settings['model'].set(path); self.settings['revision'].set(''); self.settings['adapter'].set(''); self.download.set(False)

    def choose_adapter(self):
        path = filedialog.askdirectory();
        if path: self.settings['adapter'].set(path)

    def choose_export(self):
        if self.busy: return
        path = filedialog.askdirectory()
        if not path: return
        def apply():
            cfg = select_export(Path(path), self.model_settings())
            for k in self.settings: self.settings[k].set(str(getattr(cfg,k) or ''))
            self.download.set(cfg.download); self.quantize.set(cfg.quantize)
            self.status.set('Export inventory and hashes verified; model not yet loaded')
        self.guard(apply)

    def choose_dictionary(self):
        if self.busy: return
        path = filedialog.askopenfilename(filetypes=[('Pronunciation JSON','*.json')]);
        if path:
            def apply():
                self.session.dictionary = load_pronunciations(Path(path))
                self.status.set(f'Loaded {len(self.session.dictionary)} local pronunciation annotations')
            self.guard(apply)

    def unload(self):
        if self.busy: return
        self.session.unload(); self.status.set('Model unloaded')

    def open_source(self):
        if self.busy: return
        path = filedialog.askopenfilename(filetypes=[('Text files','*.txt'),('All files','*')]);
        if path:
            def load():
                text = Path(path).read_text(encoding='utf-8-sig'); self.source.delete('1.0','end'); self.source.insert('1.0', text)
            self.guard(load)

    def generate(self):
        if self.busy: return
        def start():
            from .workbench import request
            settings = self.model_settings()
            data = {'source': self.source.get('1.0','end-1c'), 'style': self.get_style().to_dict(), 'lyrics': self.lyrics.get(), 'candidates': int(self.count.get())}
            request(data)
            if settings.download and not messagebox.askyesno('Model download', f'Allow model files for {settings.model} to be downloaded? Source text stays local.', parent=self.root): return
            self.busy = True; self.source.configure(state='disabled'); self.go.state(['disabled']); self.status.set('Working locally… loading or generating; source snapshot frozen')
            def worker():
                try: self.pending.put((True, self.session.run(settings, data)))
                except Exception as exc: self.pending.put((False, f'{type(exc).__name__}: {exc}'))
            Thread(target=worker, daemon=True).start(); self.root.after(80, self.poll)
        self.guard(start)

    def poll(self):
        try: ok, value = self.pending.get_nowait()
        except Empty:
            self.root.after(80, self.poll); return
        self.busy = False; self.source.configure(state='normal'); self.go.state(['!disabled'])
        if not ok:
            self.status.set('Generation failed; previous result, if any, retained'); messagebox.showerror('Gobshite', value, parent=self.root); return
        self.result = value
        labels = [f"{i+1} · {'PASS' if c['validation']['passed'] else 'CHECK'}" for i,c in enumerate(value['candidates'])]
        self.options['values'] = labels; self.options.current(0)
        for button in (self.copy_btn, self.save_btn, self.queue_btn, self.snapshot_btn): button.state(['!disabled'])
        if self.fixture: self.queue_btn.state(['disabled'])
        self.show_result(); self.status.set(('Fixture output · not a trained model' if self.fixture else 'Generated locally') + ' · review meaning, humour and dialect before use. Result belongs to captured input.')

    def candidate(self): return self.result['candidates'][self.options.current()]

    @staticmethod
    def display(widget, content):
        widget.configure(state='normal'); widget.delete('1.0','end'); widget.insert('1.0', content); widget.configure(state='disabled')

    def show_result(self):
        if self.result is None or self.options.current() < 0: return
        c = self.candidate(); v = c['validation']
        self.display(self.output, c['output'])
        self.verdict.set('Structural checks passed · human review required' if v['passed'] else 'CHECK: structural validation failed')
        lines = [*(f'Error: {x}' for x in v['errors']), *(f'Note: {x}' for x in v['warnings'])]
        if 'prosody' in c:
            p = c['prosody']; lines += ['Lyric diagnostics (not certified):']
            lines += [f"Line {x['line']}: {x['source']['syllables']} → {x['output']['syllables']} syllables ({x['syllable_delta']:+d}); {x['source']['confidence']}/{x['output']['confidence']}" for x in p['lines']]
            lines += [f"Rhyme lines {x['lines'][0]}/{x['lines'][1]}: {('unknown' if x['preserved'] is None else 'preserved' if x['preserved'] else 'changed')}" for x in p['known_source_rhyme_pairs']]
            if not p['known_source_rhyme_pairs']: lines.append('No annotated source rhyme pairs; rhyme preservation unknown.')
            lines += [f"Stress line {x['line']}: {'preserved' if x['stress_match'] else 'changed'}" for x in p['lines'] if x['stress_match'] is not None]
        self.display(self.diagnostics, '\n'.join(lines))

    def view_snapshot(self):
        if self.result is None: return
        window = tk.Toplevel(self.root); window.title('Captured source and style'); window.geometry('700x520')
        text = self.text(window)
        self.display(text, self.result['source'] + '\n\n--- CAPTURED STYLE ---\n' + json.dumps(self.result['style'], ensure_ascii=False, indent=2))

    def copy_output(self):
        if self.result:
            self.root.clipboard_clear(); self.root.clipboard_append(self.candidate()['output']); self.status.set('Selected rewrite copied; source unchanged')

    def save_output(self):
        if not self.result: return
        path = filedialog.asksaveasfilename(defaultextension='.txt', filetypes=[('Text files','*.txt')]);
        if path: self.guard(lambda: Path(path).write_text(self.candidate()['output'], encoding='utf-8'))

    def queue_review(self):
        if self.fixture or self.result is None: return
        path = filedialog.asksaveasfilename(defaultextension='.sqlite', filetypes=[('Review journal','*.sqlite')], confirmoverwrite=False)
        if path and messagebox.askyesno('Review queue', 'Store the captured original and all alternatives locally for manual review? Training rights remain unverified.', parent=self.root):
            def save():
                report = queue_for_review(Path(path), self.result)
                self.status.set(f"Queued {report['added']} pending candidates ({report['duplicates']} duplicates). Open review-gui to compare and approve.")
            self.guard(save)

    def close(self):
        if self.busy:
            messagebox.showinfo('Gobshite', 'A local generation is running. Close after it finishes.', parent=self.root); return
        self.session.unload(); self.root.destroy()


def run_gui():
    root = tk.Tk(); Desktop(root); root.mainloop()
