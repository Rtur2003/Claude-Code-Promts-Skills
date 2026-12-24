#!/usr/bin/env python3
"""Asks each http(s) link in Markdown files whether it still exists. The only part of doc-link-audit that uses the network.

    request_links.py docs --list      the hosts that would be asked, and how many links each has; no network
    request_links.py docs             ask them: one request for each address, two where HEAD is refused

It is a script of its own so that the skill can approve the offline check in advance and not this one. A request
tells the host your address, and an address in a file can hold text that somebody wanted to be sent.
Never asked: addresses with a user name or password, names of this machine or of a local network, and hosts that
resolve to a private, link-local, or otherwise not public address. The rule holds for every redirect too.
Exit code: 0 = no dead link among those that answered, 1 = a link answers 404 or 410, 2 = none could be checked.
Standard library only.
"""

import argparse
import concurrent.futures
import http.client
import ipaddress
import os
import re
import socket
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import apei_report  # noqa: E402
import check_links  # noqa: E402

EXAMPLE = re.compile(r"(?:.*\.)?example(?:\.(?:com|org|net))?$|.*\.(?:test|invalid)$", re.I)
LOCAL_NAME = re.compile(r"localhost$|[^.]+$|.*\.(?:localhost|local|lan|internal|intranet|corp|home|private|home\.arpa)$", re.I)


class Refused(Exception):
    """This script does not ask such an address."""


def public(address):
    """Is this IP address one of the public internet? Looks through the IPv6 forms that carry an IPv4 address."""
    ip = ipaddress.ip_address(address.split("%")[0])
    if ip.version == 6:
        inner = ip.ipv4_mapped or ip.sixtofour or (ip.teredo[1] if ip.teredo else None)
        if ip in ipaddress.ip_network("64:ff9b::/96"):
            inner = ipaddress.ip_address(int(ip) & 0xFFFFFFFF)
        if inner:
            return public(str(inner))
    return ip.is_global and not ip.is_multicast and not ip.is_reserved


def literal_address(host):
    """The IP address that a host is written as, also as 2130706433 or 0x7f.1, or None for a name."""
    try:
        return str(ipaddress.ip_address(host.split("%")[0]))
    except ValueError:
        pass
    try:
        return socket.inet_ntoa(socket.inet_aton(host)) if re.fullmatch(r"[0-9a-fx.]+", host, re.I) else None
    except OSError:
        return None


def check_address(url):
    """Raises Refused for an address that must not be asked. Looks at the text only; `connect` looks at what a name resolves to."""
    try:
        parts = urllib.parse.urlsplit(url)
        host, _ = (parts.hostname or "").rstrip("."), parts.port
    except ValueError:
        raise Refused("the address is not valid") from None
    if parts.scheme.lower() not in ("http", "https") or not host:
        raise Refused("it is no http address")
    if parts.username is not None or parts.password is not None:
        raise Refused("the address holds a user name or password")
    address = literal_address(host)
    if address and not public(address) or not address and LOCAL_NAME.match(host):
        raise Refused("it is on this machine or a local network")
    return host


def connect(place, timeout=None, source_address=None, **_):
    """Opens a connection only to a public address, and to the very address that was looked at."""
    host, port = place
    problem = None
    found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    if not all(public(entry[4][0]) for entry in found):
        raise Refused("the name leads to a private or link-local address")
    for family, kind, protocol, _, target in found:
        link = None
        try:
            link = socket.socket(family, kind, protocol)
            link.settimeout(timeout if isinstance(timeout, (int, float)) else 15)
            link.connect(target)
            return link
        except OSError as error:
            problem = error
            if link:
                link.close()
    raise problem or OSError("the name has no address")


class Http(http.client.HTTPConnection):
    def __init__(self, *args, **more):
        super().__init__(*args, **more)
        self._create_connection = connect


class Https(http.client.HTTPSConnection):
    def __init__(self, *args, **more):
        super().__init__(*args, **more)
        self._create_connection = connect


class HttpHandler(urllib.request.HTTPHandler):
    def http_open(self, request):
        return self.do_open(Http, request)


class HttpsHandler(urllib.request.HTTPSHandler):
    def https_open(self, request):
        return self.do_open(Https, request)


class Redirects(urllib.request.HTTPRedirectHandler):
    def __init__(self, through_proxy):
        self.through_proxy = through_proxy

    def redirect_request(self, request, fp, code, message, headers, address):
        try:
            look_first(address, self.through_proxy)
        except Refused:
            fp.close()  # nobody else sees this answer again
            raise
        return super().redirect_request(request, fp, code, message, headers, address)


def look_first(url, through_proxy):
    host = check_address(url)
    if through_proxy:  # the proxy opens the connection, so look the name up here where that is possible
        try:
            found = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
        except OSError:
            return  # only the proxy knows the name
        if not all(public(entry[4][0]) for entry in found):
            raise Refused("the name leads to a private or link-local address")


def opener_for(url):
    parts, proxies = urllib.parse.urlsplit(url), urllib.request.getproxies()
    through_proxy = bool(proxies.get(parts.scheme.lower()) or proxies.get("all")) and not urllib.request.proxy_bypass(parts.hostname or "")
    if through_proxy:
        return urllib.request.build_opener(Redirects(True)), True
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), HttpHandler, HttpsHandler, Redirects(False)), False


def ask(url):
    """(problem or None, True when the page is certainly gone)"""
    url = urllib.parse.quote(url.partition("#")[0], safe="%/:=&?~#+!$,;'@()*[]")
    for method in ("HEAD", "GET"):
        request = urllib.request.Request(url, method=method, headers={"User-Agent": "Mozilla/5.0 (compatible; doc-link-audit)"})
        try:
            opener, through_proxy = opener_for(url)
            look_first(url, through_proxy)
            with opener.open(request, timeout=15):
                return None, False
        except urllib.error.HTTPError as error:
            error.close()
            if method == "GET":
                return f"HTTP {error.code}", error.code in (404, 410)
        except Exception as error:  # no answer is not the same as no page
            reason = getattr(error, "reason", error)
            return (f"not asked: {reason}" if isinstance(reason, Refused) else f"{type(error).__name__}: {error}"), False
    return None, False


def host_of(url):
    try:
        return (urllib.parse.urlsplit(url).hostname or "?").rstrip(".")
    except ValueError:
        return "?"


def main():
    parser = argparse.ArgumentParser(description="Ask each http(s) link in Markdown files whether it still exists.")
    parser.add_argument("root", nargs="?", default=".", help="folder or Markdown file (default: the current directory)")
    parser.add_argument("--list", action="store_true", help="print the hosts that would be asked and stop; no network")
    parser.add_argument("--skip-host", action="append", default=[], metavar="HOST", help="do not ask this host or its subdomains; can be repeated")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    if not os.path.exists(args.root):
        print(f"error: {args.root} does not exist", file=sys.stderr)
        return 2
    report = apei_report.Report("doc-link-audit (external links)", "link")
    pages = check_links.Audit(args.root, args.exclude, apei_report.Report("doc-link-audit", "Markdown file"))
    pages.run()
    if not pages.report.checked:
        print("nothing was checked: no Markdown file", file=sys.stderr)
        return 2
    skipped = [host.lower().lstrip(".") for host in args.skip_host]
    urls, refused = [], {}
    for url in pages.external:
        host = host_of(url).lower()
        if EXAMPLE.match(host) or any(host == name or host.endswith("." + name) for name in skipped):
            continue
        try:
            check_address(url)
            urls.append(url)
        except Refused as reason:
            refused[url] = str(reason)
    if args.list:
        hosts = Counter(map(host_of, urls))
        for host, count in sorted(hosts.items(), key=lambda item: (-item[1], item[0])):
            apei_report.write(f"{count:>5}  {host}")
        apei_report.write(f"{len(urls)} link(s) to {len(hosts)} host(s) would be asked; {len(refused)} refused")
        return 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        for url, (problem, gone) in zip(urls, pool.map(ask, urls)):
            report.checked += problem is None or gone  # a host that does not answer was not checked
            for name, line, page in pages.external[url] if problem else []:
                if gone:
                    report.add("HIGH", "dead-url", name, line, f"{url} answers {problem}", page.lines[line - 1].strip(), page.lines)
                else:
                    report.skip(f"{name}:{line}", f"{url}: {problem}", incomplete=False)
    for url, reason in refused.items():
        for name, line, _ in pages.external[url]:
            report.skip(f"{name}:{line}", f"not asked: {reason}", incomplete=False)
    report.note(f"{len(urls)} external link(s) requested")
    if not urls:
        report.checked = pages.report.checked
        report.unit = "Markdown file without an external link to ask"
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
