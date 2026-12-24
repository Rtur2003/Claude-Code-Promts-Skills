"""Tests for a11y-check (plugins/apei-web). No network, standard library only."""

import importlib.util
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_scripts import TempCase, call_main, write

WEB = Path(__file__).resolve().parents[1] / "plugins" / "apei-web" / "skills"


def load(skill, script):
    path = WEB / skill / "scripts" / script
    if str(path.parent) not in sys.path:
        sys.path.insert(0, str(path.parent))
    spec = importlib.util.spec_from_file_location(f"web_{path.stem}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


tool = load("a11y-check", "check_a11y.py")


class A11yCase(TempCase):
    def run_on(self, name, text, *args):
        write(self.root, {name: text})
        code, output = call_main(tool, self.root / name, "--format", "json", *args)
        report = json.loads(output)
        return code, [(f["severity"], f["rule"], f["line"]) for f in report["findings"]], report

    def rules(self, text, name="a.tsx"):
        return [f[1] for f in self.run_on(name, text)[1]]

    def catches(self, rule, *texts, name="a.tsx"):
        for text in texts:
            self.assertIn(rule, self.rules(text, name), text)

    def quiet(self, *texts, name="a.tsx"):
        for text in texts:
            self.assertEqual(self.rules(text, name), [], text)


class Reading(A11yCase):
    def test_jsx_among_types_strings_regex_and_comments(self):
        source = """
import { useState } from "react";
type Setter = <T>(value: T) => void;
const generic = <T,>(value: T) => value;
const small = a < b && c > d;
const pattern = /<img src="x">/g;           // <img src="comment">
const text = `<img src=${1 < 2 ? "a" : "b"}>`;
/* <img src="x" /> */
export function Page<T extends object>({ items }: { items: Array<T> }) {
  const [open, setOpen] = useState<boolean>(false);
  return (
    <>
      {/* <img src="hidden.png" /> */}
      {items.map((item) => <li key={item.id}>it's fine {open ? <b>yes</b> : null}</li>)}
      <Menu<string> icon={<img src="real.png" />} />
    </>
  );
}
"""
        code, findings, _ = self.run_on("page.tsx", source)
        self.assertEqual(findings, [("HIGH", "img-alt", 15)])
        self.assertEqual(code, 1)

    def test_vue_and_svelte(self):
        vue = "<script setup>const a = '<img>'</script>\n<template>\n  <img :src='a'>\n  <MyImg src='b' />\n  <p>{{ a < b }}</p>\n  <img v-bind='all'>\n</template>\n"
        self.assertEqual(self.run_on("a.vue", vue)[1], [("HIGH", "img-alt", 3)])
        svelte = "<script>let x = 1 < 2;</script>\n{#each list as item (item.id)}\n  <img src={item.src}>\n  <img {src} {alt}>\n  <img {...rest}>\n{/each} it's / fine\n{#if a}<button onclick={go}>Go</button>{/if} Copy</p>\n"
        self.assertEqual(self.run_on("a.svelte", svelte)[1], [("HIGH", "img-alt", 3)])

    def test_not_read_and_nothing_to_read(self):
        code, output = call_main(tool, self.root)
        self.assertEqual(code, 2, output)
        code, output = call_main(tool, self.root / "missing")
        self.assertEqual(code, 2, output)
        code, _, report = self.run_on("broken.tsx", "export const A = () => <div><span></div>;")
        self.assertEqual(code, 2)
        self.assertIn("could not be read", report["not_checked"][0]["reason"])
        write(self.root, {"x/page.astro": "<img>", "x/ok page é.html": "<p>hi</p>"})
        code, output = call_main(tool, self.root / "x")
        self.assertEqual(code, 0, output)
        self.assertIn("Not read: 1 .astro", output)


class Rules(A11yCase):
    def test_images(self):
        self.catches("img-alt", "const a = <img src='x' />;")
        self.catches("img-alt", "<input type='image' src='go.png'>", "<img src=x>", name="a.html")
        self.quiet("const a = <img src='x' alt='' />;", "const a = <img {...props} />;", "const a = <Image src='x' />;",
                   "const a = <img alt={alt} />;", "const a = <span aria-hidden='true'><img src='x' /></span>;", "const a = <img role='presentation' src='x' />;")
        self.quiet("<img {% if a %}alt='x'{% endif %} src='x'>", "<!-- <img src=x> -->", name="a.html")

    def test_click(self):
        self.catches("click-no-keyboard", "const a = <div onClick={open}>Open</div>;", "const a = <a onClick={open}>Open</a>;", "const a = <div role='button' onClick={open}>Open</div>;")
        self.catches("click-no-keyboard", "<template><span @click='go'>Go</span></template>", name="a.vue")
        self.catches("click-no-keyboard", "<div on:click={go}>Go</div>", name="a.svelte")
        self.catches("click-no-role", "const a = <div tabIndex={0} onKeyDown={k} onClick={open}>Open</div>;")
        self.quiet("const a = <button onClick={open}>Open</button>;", "const a = <Card onClick={open}>Open</Card>;",
                   "const a = <div onClick={(e) => e.stopPropagation()}>text</div>;",
                   "const a = <li onClick={open}><a href='/x'>Open</a></li>;", "const a = <div className='backdrop' onClick={close} />;",
                   "const a = <div className='overlay' onClick={onClose}><p>x</p></div>;",
                   "const a = <div role='button' tabIndex={0} onKeyDown={k} onClick={open}>Open</div>;", "const a = <div {...press} onClick={open}>Open</div>;",
                   "const a = <a href='/x' onClick={track}>Open</a>;", "const a = <div onClick={mark} onChange={mark}><Fields /></div>;",
                   "const a = <span onClick={(e) => { e.preventDefault(); e.stopPropagation(); }}>x</span>;", "const a = <div onClick={openLink} dangerouslySetInnerHTML={{ __html: h }} />;")

    def test_control_name(self):
        icon = "import { X } from 'lucide-react';\nimport { Button } from './button';\nconst a = "
        self.catches("control-name", icon + "<button onClick={c}><X /></button>;", icon + "<a href='/x'><svg><path /></svg></a>;", icon + "<button>{open ? <X /> : <X size={2} />}</button>;")
        self.assertEqual(self.run_on("a.tsx", icon + "<Button size='icon'><X /></Button>;")[1], [("MEDIUM", "control-name", 3)])
        self.catches("control-name", "<button type='button'><i class='fa fa-x'></i></button>", name="a.html")
        self.quiet(icon + "<button aria-label='Close'><X /></button>;", icon + "<button><X /> Close</button>;", icon + "<button><X /><span className='sr-only'>Close</span></button>;",
                   icon + "<button><Label /></button>;", icon + "<button>{label}</button>;", icon + "<button>{open ? <X /> : label}</button>;", icon + "<button><img src='x' alt='Close' /></button>;",
                   icon + "<button><svg><title>Close</title></svg></button>;", icon + "<Button size='icon' tooltip='Close'><X /></Button>;", icon + "<Button><X />{text}</Button>;",
                   icon + "<Trigger render={<button type='button' />}>Open</Trigger>;", icon + "<button dangerouslySetInnerHTML={{ __html: h }} />;", icon + "<button {...props}><X /></button>;")
        self.quiet("<a id='top'></a><button><span title='Close'></span></button>", name="a.html")

    def test_fields(self):
        page = "<!doctype html><html lang='en'><body>{}</body></html>"
        self.assertEqual(self.run_on("a.html", page.format("<input type='text'>"))[1], [("HIGH", "input-label", 1)])
        self.assertEqual(self.run_on("a.html", page.format("<input placeholder='Name'>"))[1], [("MEDIUM", "input-label", 1)])
        self.quiet(page.format("<label for='n'>Name</label><input id='n'>"), page.format("<label>Name <input></label>"), page.format("<input type='submit'><input type='hidden' name='t'>"),
                   page.format("<input aria-label='Name'>"), "<input id='name'>", name="a.html")
        self.catches("input-label", "const a = <div><input value={v} onChange={c} /></div>;")
        self.quiet("const a = <input value={v} />;", "const a = <Field label='x'><div><input /></div></Field>;", "const a = <div><input id={id} /></div>;", "const a = <div><input {...field} /></div>;")

    def test_label_in_name(self):
        self.catches("label-in-name", "const a = <button aria-label='Submit form'>Send</button>;", "const a = <Button aria-label='Close'>Cancel</Button>;")
        self.quiet("const a = <button aria-label='Send message'>Send</button>;", "const a = <button aria-label='Close'>×</button>;", "const a = <button aria-label='Close'>{text}</button>;",
                   "const a = <button aria-label={t('x')}>Send</button>;", "const a = <a href='/' aria-label='Docs (new tab)'>Docs <span aria-hidden='true'>go</span></a>;")

    def test_aria(self):
        self.catches("aria-role", "const a = <div role='buton'>x</div>;")
        self.catches("aria-attribute", "const a = <div aria-labeledby='x' />;", "const a = <div ariaLabel='x' />;", "const a = <div aria-expanded='yes' />;", "const a = <Button aria-lable='x'>y</Button>;")
        self.catches("tabindex-positive", "const a = <p tabIndex={3}>x</p>;")
        self.quiet("const a = <Message role='assistant' />;", "const a = <div role={role} />;", "const a = <div role='doc-footnote img' />;", "const a = <div aria-expanded={open} aria-current='page' aria-hidden />;", "const a = <p tabIndex={-1}>x</p>;")

    def test_hidden_focusable(self):
        self.catches("hidden-focusable", "const a = <button aria-hidden='true'>x</button>;", "const a = <div aria-hidden='true'><a href='/x'>x</a></div>;")
        self.quiet("const a = <button aria-hidden='true' tabIndex={-1}>x</button>;", "const a = <div aria-hidden={!open}><a href='/x'>x</a></div>;",
                   "const a = <div className='modal' aria-hidden='true'><button>x</button></div>;", "const a = <a href='/x'><svg aria-hidden='true' />x</a>;", "const a = <div aria-hidden='true' inert=''><a href='/'>x</a></div>;")

    def test_document(self):
        self.catches("html-lang", "<html><body><p>x</p></body></html>", "<html lang=''><body></body></html>", "<html lang='english'><body></body></html>", name="a.html")
        self.catches("html-lang", "const a = <html><body>{children}</body></html>;")
        self.quiet("<html lang='pt-BR'><body></body></html>", "<html lang='{{ lang }}'><body></body></html>", "<p>fragment</p>", name="a.html")
        self.catches("viewport-zoom", "<meta name='viewport' content='width=device-width, user-scalable=no'>", "<meta name=viewport content='maximum-scale=1.0'>", name="a.html")
        self.catches("viewport-zoom", "export const viewport: Viewport = {\n  width: 'device-width',\n  maximumScale: 1,\n};\nexport default () => <p>x</p>;")
        self.quiet("<meta name='viewport' content='width=device-width, initial-scale=1, maximum-scale=5'>", name="a.html")
        self.catches("autoplay", "<video autoplay src=x></video>", "<audio autoplay src=x></audio>", name="a.html")
        self.quiet("<video autoplay muted controls src=x></video>", "<video controls src=x><track kind=captions src=y></video>", name="a.html")
        self.assertEqual(self.run_on("a.html", "<html lang=en><body><h1>a</h1><h3>b</h3></body></html>")[1], [("LOW", "heading-jump", 1)])
        self.quiet("<h1>a</h1><h3>a component does not know its place</h3>", "<html lang=en><body><h2>a</h2><h3>b</h3><h2>c</h2></body></html>", name="a.html")

    def test_language_set_by_script(self):
        write(self.root, {"p/index.html": "<html><body></body></html>", "p/src/i18n.ts": "document.documentElement.lang = locale;"})
        self.assertEqual(call_main(tool, self.root / "p")[0], 0)

    def test_focus_outline(self):
        self.assertEqual(self.run_on("a.css", "/* x */\n*:focus { outline: none; }")[1], [("HIGH", "focus-outline", 2)])
        self.catches("focus-outline", "button { outline: 0 }", "a { color: red; &:focus { outline: none; } }", name="a.scss")
        self.quiet("button:focus { outline: none; box-shadow: 0 0 0 2px blue }", "a:focus { outline: none } a:focus-visible { outline: 2px solid }",
                   "button:focus:not(:focus-visible) { outline: none }", ".panel { outline: none }", "[tabindex='-1']:focus { outline: none }",
                   "input:focus { outline: none }", "* { outline: none } :focus-visible { outline: 2px solid blue }", "button { outline: none; &:focus { border-color: red } }", name="a.scss")
        self.catches("focus-outline", "const a = <button className='p-2 focus:outline-none'>x</button>;", "const a = <button style={{ outline: 'none' }}>x</button>;")
        self.quiet("const a = <button className='outline-none focus-visible:ring-2'>x</button>;", "const a = <div className='outline-none'>x</div>;")


class SecondLook(A11yCase):
    """Wrong HIGH findings of the run on projects that nobody had used before (24 December 2026)."""

    def test_a_tooltip_component_can_name_its_button(self):
        self.quiet('export const A = () => <Tooltip title="Delete"><button type="button" onClick={remove}><TrashIcon /></button></Tooltip>;',
                   'export const A = () => <Tooltip content={t("goBack")}><button type="button"><Icon name="left" /></button></Tooltip>;')
        self.catches("control-name", "export const A = () => <Card><button type='button'><TrashIcon /></button></Card>;",
                     "export const A = () => <Button title='Delete'><a href='/x'><TrashIcon /></a></Button>;",
                     "export const A = () => <Tooltip title='Delete'><div><button type='button'><TrashIcon /></button></div></Tooltip>;")

    def test_a_translation_directive_writes_the_text(self):
        self.quiet("""<div><button (click)="send()" [translate]="'Send'"></button></div>""", '<div><button (click)="send()" transloco="send"></button></div>', name="a.component.html")
        self.catches("control-name", '<div><button (click)="send()" translate="no"><i class="x"></i></button></div>', name="a.component.html")

    def test_a_named_handler_that_only_stops_the_click(self):
        for made in ("const keep = (e: MouseEvent) => e.preventDefault();", "const keep = (e) => {\n  e.stopPropagation();\n};", "function keep(e: React.MouseEvent) {\n  e.stopPropagation();\n}"):
            self.quiet(made + "\nexport const A = ({ menu }) => <Link href='/x'><div onClick={keep}>{menu}</div></Link>;")
        for made in ("const keep = (e) => { e.preventDefault(); save(); };", "function keep(e) {\n  e.preventDefault();\n  save();\n}", "const keep = (e) => {\n  e.preventDefault();\n  save();\n};", "import { keep } from './x';"):
            self.catches("click-no-keyboard", made + "\nexport const A = () => <div onClick={keep}>Save</div>;")

    def test_a_component_that_hands_its_role_to_the_child(self):
        self.quiet("export const A = () => <DropdownMenuItem asChild><div onClick={() => signOut()}>{t('logout')}</div></DropdownMenuItem>;")
        self.catches("click-no-keyboard", "export const A = () => <Card><div onClick={() => signOut()}>{t('logout')}</div></Card>;")

    def test_a_click_that_the_caller_hands_in(self):
        def severity(source, name="a.tsx"):
            return [f[0] for f in self.run_on(name, source)[1]]
        for source in ("export const Card = ({ title, onClick }) => <div onClick={onClick}>{title}</div>;", "export function Card({ onClick = () => {}, title }: Props) {\n  return <div onClick={onClick}>{title}</div>;\n}",
                       "export const Card = (props) => <div onClick={props.onClick}>{props.title}</div>;", "export const Card = (props) => {\n  const { onClick, title } = props;\n  return <div onClick={() => onClick?.()}>{title}</div>;\n};",
                       "export const Card = React.memo(({ title, onClick }: Props) => <span onClick={(e) => onClick(e)}>{title}</span>);", "export const Card = forwardRef(({ onClick, title }, ref) => <div onClick={onClick}>{title}</div>);"):
            self.assertEqual(severity(source), ["MEDIUM"], source)
        self.assertEqual(severity("<template><div @click=\"$emit('click')\">Save</div></template>", "a.vue"), ["MEDIUM"])
        for source in ("export const Card = ({ title }) => {\n  const onClick = () => save();\n  return <div onClick={onClick}>{title}</div>;\n};", "export const Card = () => {\n  const { onClick } = useSave();\n  return <div onClick={onClick}>Save</div>;\n};",
                       "import { onClick } from './save';\nexport const Card = () => <div onClick={onClick}>Save</div>;", "export const Row = ({ onDelete }) => <div onClick={onDelete}>Delete</div>;",
                       "export const Card = ({ onClick }) => <div onClick={() => { save(); onClick(); }}>Save</div>;"):
            self.assertEqual(severity(source), ["HIGH"], source)

    def test_a_ring_for_the_controls_by_name_replaces_a_reset_for_all(self):
        self.quiet("*:focus { outline: none; }\na, button, select {\n  &:focus-visible { @include focus-ring; }\n}\n", name="a.scss")
        self.catches("focus-outline", "*:focus { outline: none; }\n.card:focus-visible { outline: 2px solid; }\n", name="a.scss")


class Structure(A11yCase):
    """The rules in structure_rules.py: how elements belong together."""

    PAGE = "<html lang=en><head><title>T</title></head><body>%s</body></html>"

    def test_label_that_points_nowhere(self):
        self.catches("label-target", "const a = <div><label htmlFor='mail'>Mail</label><input name='mail' /></div>;",
                     "const a = <div><label htmlFor='mail'>Mail</label><input id='email' /></div>;", "const a = <div><label htmlFor='x'>Mail</label><div id='x'>y</div></div>;")
        self.catches("label-target", self.PAGE % "<label for=x>Mail</label><p>text</p>", name="a.html")
        self.quiet("const a = <div><label htmlFor='mail'>Mail</label><input id='mail' /></div>;", "const a = <div><label htmlFor='mail'>Mail</label><MailField /></div>;",
                   "const a = <div><label htmlFor='mail'>Mail</label><input {...register('mail')} /></div>;", "const a = <div><label htmlFor='mail'>Mail</label><input id={id} /></div>;",
                   "const a = <label htmlFor='mail'>Mail</label>;", "const a = <div><label htmlFor='mail'>Mail</label><Input id='mail' /></div>;")
        self.quiet("<template><div><label for='lang'>L</label><languages id='lang' /></div></template>", name="a.vue")

    def test_table_without_headers(self):
        row = "<tr><td>Ann</td><td>4</td></tr>"
        self.assertEqual(self.run_on("a.html", f"<table>{row}{row}</table>")[1], [("MEDIUM", "table-header", 1)])
        self.assertEqual(self.run_on("a.html", f"<table><thead><tr><td>Name</td><td>Age</td></tr></thead><tbody>{row}</tbody></table>")[1], [("HIGH", "table-header", 1)])
        self.catches("table-header", "const a = <table><tbody>{rows.map((r) => <tr key={r.id}><td>{r.name}</td><td>{r.age}</td></tr>)}</tbody></table>;")
        self.quiet(f"<table><tr><th>Name</th><th>Age</th></tr>{row}</table>", f"<table role=presentation>{row}{row}</table>", f"<table cellpadding=0>{row}{row}</table>", "<table><tr><td>only</td></tr><tr><td>one</td></tr></table>",
                   "<table><tr><td>Name</td><td><input aria-label=Name></td></tr><tr><td>Age</td><td><input aria-label=Age></td></tr></table>",
                   "<table><tr><td>1</td><td><pre>a</pre></td></tr><tr><td>2</td><td><pre>b</pre></td></tr></table>", name="a.html")
        self.quiet(row and f"<table>{row}{row}</table>", name="templates/emails/a.html")
        self.quiet("const a = <table><Head /><tbody>{rows.map((r) => <tr><td>{r.name}</td><td>{r.age}</td></tr>)}</tbody></table>;")

    def test_lists(self):
        self.catches("list-structure", "const a = <ul>{x.map((i) => <div key={i}>{i}</div>)}</ul>;", "const a = <div><li>a</li></div>;", "const a = <dl><span>a</span></dl>;", "const a = <dl><dd>a</dd><dd>b</dd></dl>;")
        self.quiet("const a = <ul>{x.map((i) => <li key={i}>{i}</li>)}</ul>;", "const a = <ul><Item /></ul>;", "const a = <ul role='menu'><div role='menuitem' tabIndex={0} onKeyDown={f}>a</div></ul>;",
                   "const a = <li>a</li>;", "const a = <dl><div><dt>a</dt><dd>b</dd></div></dl>;", "const a = <ul><>{x.map((i) => <li>{i}</li>)}</></ul>;")
        self.quiet("<ul><li{% if a %} class=b{% endif %}>x</li></ul>", name="a.html")

    def test_links_that_name_nothing(self):
        self.assertEqual(self.run_on("a.tsx", "const a = <div><p>News of today.</p><p><a href='/n'>Read more...</a></p></div>;")[1], [("MEDIUM", "link-text", 1)])
        self.assertEqual(self.run_on("a.html", "<p>For the price list <a href=/p>click here</a>.</p>")[1], [("LOW", "link-text", 1)])
        self.catches("link-text", "const a = <div><h3>Preise</h3><Link to='/p'>Mehr erfahren</Link></div>;", "const a = <p><a href='/x'>Buraya tıklayın</a></p>;")
        self.quiet("const a = <p>Prices went up. <a href='/n'>Read more</a></p>;", "const a = <p><a href='/n'>Read more<span className='sr-only'> about prices</span></a></p>;",
                   "const a = <p><a href='/n' aria-label='Read more about prices'>Read more</a></p>;", "const a = <p><a href='/n'>Read more about prices</a></p>;", "const a = <p><a href='/n'>{t('more')}</a></p>;",
                   "const a = <Link to='/n'>Read more</Link>;", "const a = <div><a href='/here'>Here comes the sun</a></div>;")

    def test_control_in_a_control(self):
        self.assertEqual(self.run_on("a.tsx", "const a = <a href='/x'><span><button type='button'>Go</button></span></a>;")[1], [("HIGH", "nested-control", 1)])
        self.assertEqual(self.run_on("a.tsx", "const a = <Link href='/x'><Button>Go</Button></Link>;")[1], [("MEDIUM", "nested-control", 1)])
        self.catches("nested-control", "const a = <div role='tab' tabIndex={0} onKeyDown={k}><h4><a href='#x'>One</a></h4></div>;")
        self.quiet("const a = <Button asChild><Link href='/x'>Go</Link></Button>;", "const a = <Link href='/x'><Button as='span'>Go</Button></Link>;", "const a = <a href='/x'><span>Go</span></a>;", "const a = <a id='x'><button>Go</button></a>;",
                   "const a = <button><input type='hidden' />Go</button>;")

    def test_role_needs_its_state(self):
        self.assertEqual(self.run_on("a.tsx", "const a = <div role='checkbox' tabIndex={0} onKeyDown={k} onClick={f}>On</div>;")[1], [("HIGH", "role-state", 1)])
        self.catches("role-state", "const a = <div role='heading'>On</div>;", "const a = <div role='slider' tabIndex={0} aria-label='x' />;")
        self.quiet("const a = <div role='checkbox' aria-checked={on} tabIndex={0} onKeyDown={k} onClick={f}>On</div>;", "const a = <label><input type='checkbox' role='switch' />x</label>;", "const a = <div role='switch' {...props}>x</div>;",
                   "const a = <h2 role='heading'>x</h2>;")

    def test_sign_in_fields(self):
        self.assertEqual(self.run_on("a.tsx", "const a = <label>P<input type='password' onPaste={(e) => e.preventDefault()} /></label>;")[1], [("HIGH", "paste-blocked", 1)])
        self.catches("paste-blocked", "<label>P<input type=password onpaste='return false'></label>", name="a.html")
        self.catches("paste-blocked", "<template><label>P<input autocomplete='one-time-code' @paste.prevent /></label></template>", name="a.vue")
        self.catches("autocomplete", "const a = <label>N<input autoComplete='firstname' /></label>;")
        self.quiet("const a = <label>P<input type='password' onPaste={(e) => { e.preventDefault(); fill(e.clipboardData.getData('text')); }} /></label>;", "const a = <label>T<input onPaste={(e) => e.preventDefault()} /></label>;",
                   "const a = <label>N<input autoComplete='section-a shipping given-name' /></label>;", "const a = <label>N<input autoComplete='off' /></label>;", "const a = <label>N<input autoComplete='false' /></label>;", "const a = <label>N<input autoComplete='username webauthn' /></label>;")

    def test_text_alternatives(self):
        self.catches("alt-text", "const a = <img src='x' alt='IMG_2041.jpg' />;", "const a = <img src='x' alt='image' />;")
        self.catches("img-alt", "const a = <svg role='img' viewBox='0 0 1 1'><path d='M0 0' /></svg>;", "import Image from 'next/image';\nconst a = <Image src='x' width={1} height={1} />;")
        self.catches("frame-title", "const a = <iframe src='https://maps.example' />;")
        self.catches("captions", "<video controls src=x></video>", name="a.html")
        self.quiet("const a = <img src='x' alt='Image of a red bicycle' />;", "const a = <svg role='img' aria-label='Up'><path d='M0 0' /></svg>;", "const a = <svg role='img'><title>Up</title></svg>;",
                   "import { Image } from './ui';\nconst a = <Image src='x' />;", "import Image from 'next/image';\nconst a = <Image src='x' alt='' />;", "import Image from 'next/image';\nconst a = <Image {...p} />;",
                   "const a = <iframe title='Map' src='https://maps.example' />;", "const a = <iframe hidden src='x' />;")

    def test_text_that_is_not_on_the_screen(self):
        self.quiet("const a = <a href='/' aria-label='Home'><svg><title>Logo Acme</title><path d='M0 0' /></svg></a>;", "const a = <button aria-label='Abort upload'><i className='material-icons'>cancel</i></button>;",
                   "const a = <div className='hidden'><img src='x' /></div>;", "const a = <button><span className='btnText'></span></button>;", "const a = <span onClick={() => {}}>x</span>;")
        self.catches("label-in-name", "const a = <button aria-label='Abort upload'><i className='material-icons'>cancel</i>Stop it</button>;")
        self.catches("img-alt", "const a = <div className='hidden md:block'><img src='x' /></div>;")

    def test_jsx_that_becomes_a_picture(self):
        card = "export default function Image() { return new ImageResponse(<div><img src='x' /><table><tbody><tr><td>a</td><td>b</td></tr></tbody></table></div>); }\n"
        for source in ("import { ImageResponse } from 'next/og';\n", "import { ImageResponse } from '@vercel/og';\n", "import { ImageResponse } from 'next/server';\n"):
            self.assertEqual(self.rules(source + card, "app/opengraph-image.tsx"), [], source)
        self.catches("img-alt", "import { NextResponse } from 'next/server';\nexport const a = <img src='x' />;")

    def test_the_page(self):
        self.catches("page-title", "<html lang=en><head></head><body>x</body></html>", "<html lang=en><head><title></title></head><body>x</body></html>", name="a.html")
        self.catches("timed-refresh", "<meta http-equiv=refresh content='30'>", name="a.html")
        self.catches("moving-text", "<marquee>sale</marquee>", name="a.html")
        self.catches("change-navigates", "<select aria-label=x onchange='this.form.submit()'></select>", "<select aria-label=x onchange='location.href=this.value'></select>", name="a.html")
        self.catches("empty-heading", "const a = <h2 className='x'></h2>;")
        self.quiet("<html lang=en><head>{% include 'head.html' %}</head><body>x</body></html>", "<meta http-equiv=refresh content='0; url=/new'>", "<select aria-label=x onchange='show(this.value)'></select>", "<h2 class=title></h2>", "<p>marquee</p>", name="a.html")
        self.quiet("const a = <h2>{title}</h2>;", "const a = <h2 {...p} />;", "const a = <h2 dangerouslySetInnerHTML={x} />;")

    def test_references_on_a_finished_page(self):
        self.catches("aria-reference", self.PAGE % "<div role=region aria-labelledby=gone>x</div>", name="a.html")
        self.quiet(self.PAGE % "<h2 id=t>T</h2><div role=region aria-labelledby=t>x</div>", self.PAGE % "<div role=region aria-labelledby=late>x</div><script src=a.js></script>", name="a.html")


class Angular(A11yCase):
    def test_template(self):
        source = """<label for="mail">Mail</label>
@if (items.length > 0 && a<b) {
  <img [src]="logo">
  <a [routerLink]="['/x']" (click)="log()">Orders</a>
  <span (click)="open()">Open</span>
  <div role="button" tabindex="0" (click)="open()" (keydown.enter)="open()">Open</div>
  <button mat-icon-button (click)="drop()"><mat-icon>delete</mat-icon></button>
  <button aria-label="Save">@if (busy) { Saving } @else { Go }</button>
} @else {
  <ul>@for (i of items; track i.id) { <li>{{ i.name }}</li> }</ul>
}
"""
        self.assertEqual(self.run_on("a.component.html", source)[1], [("HIGH", "img-alt", 3), ("HIGH", "click-no-keyboard", 5), ("HIGH", "control-name", 7)])

    def test_inline_template_keeps_the_line(self):
        source = "import { Component } from '@angular/core';\n@Component({\n  selector: 'a',\n  template: `\n    <img [src]=\"x\">\n    <img [src]=\"x\" [alt]=\"y\">\n  `,\n})\nexport class A {}\n"
        self.assertEqual(self.run_on("a.component.ts", source)[1], [("HIGH", "img-alt", 5)])
        self.assertEqual(self.run_on("a.ts", "export const a = `<img src='x'>`;\n")[1], [])

    def test_an_address_is_no_block(self):
        self.quiet("<p (click)=\"$event.stopPropagation()\"> mail me @ home, or @if you like } </p>", name="a.component.html")


class Modes(A11yCase):
    def test_base_only_reports_changed_tags(self):
        write(self.root, {"a.tsx": "export const A = () => (\n  <div>\n    <img src='old' />\n  </div>\n);\n"})
        self.git("init", "-q", "-b", "trunk")
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        self.git("switch", "-qc", "feature")
        code, output = call_main(tool, self.root, "--base", "trunk")
        self.assertEqual(code, 0, output)
        self.assertIn("nothing in this change concerns this check", output)
        write(self.root, {"a.tsx": "export const A = () => (\n  <div>\n    <img src='old' />\n    <img\n      src='new'\n    />\n  </div>\n);\n"})
        code, output = call_main(tool, self.root, "--base", "trunk")
        self.assertEqual(code, 1, output)
        self.assertIn("a.tsx:4", output)
        self.assertNotIn("a.tsx:3", output)
        self.assertEqual(call_main(tool, self.root, "--base", "nowhere")[0], 2)

    def test_allow_comment_tests_and_strict(self):
        write(self.root, {"p/a.html": "<!-- apei-allow: decorated by the CMS -->\n<img src=x>", "p/b.test.tsx": "const a = <img />;"})
        code, output = call_main(tool, self.root / "p")
        self.assertEqual(code, 0, output)
        self.assertIn("decorated by the CMS", output)
        self.assertEqual(call_main(tool, self.root / "p", "--include-tests")[0], 1)
        write(self.root, {"q/a.html": "<p tabindex=2>x</p>"})
        self.assertEqual(call_main(tool, self.root / "q")[0], 0)
        self.assertEqual(call_main(tool, self.root / "q", "--strict")[0], 1)


if __name__ == "__main__":
    unittest.main()
