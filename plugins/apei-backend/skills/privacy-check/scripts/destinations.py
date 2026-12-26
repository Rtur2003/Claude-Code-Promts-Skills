"""Known analytics, advertising, and session-recording services, by host and by package name.

Only services whose purpose is to collect data about people or devices are listed. Error tracking is
listed too, because its events carry request data unless it is told not to send them.
"""

import re

HOSTS = {
    "google-analytics.com": "Google Analytics", "analytics.google.com": "Google Analytics", "googletagmanager.com": "Google Tag Manager", "doubleclick.net": "Google Ads",
    "googleadservices.com": "Google Ads", "googlesyndication.com": "Google Ads", "connect.facebook.net": "Meta Pixel", "graph.facebook.com": "Meta", "static.ads-twitter.com": "X Ads",
    "analytics.twitter.com": "X Ads", "analytics.tiktok.com": "TikTok Pixel", "snap.licdn.com": "LinkedIn Insight", "px.ads.linkedin.com": "LinkedIn Insight", "ct.pinterest.com": "Pinterest Tag",
    "sc-static.net": "Snap Pixel", "bat.bing.com": "Microsoft Ads", "clarity.ms": "Microsoft Clarity, session recording", "hotjar.com": "Hotjar, session recording", "hotjar.io": "Hotjar, session recording",
    "fullstory.com": "FullStory, session recording", "logrocket.io": "LogRocket, session recording", "logrocket.com": "LogRocket, session recording", "lr-ingest.io": "LogRocket, session recording",
    "mouseflow.com": "Mouseflow, session recording", "smartlook.com": "Smartlook, session recording", "inspectlet.com": "Inspectlet, session recording", "luckyorange.com": "Lucky Orange, session recording",
    "segment.com": "Segment", "segment.io": "Segment", "mixpanel.com": "Mixpanel", "amplitude.com": "Amplitude", "posthog.com": "PostHog", "heapanalytics.com": "Heap", "heap-api.com": "Heap",
    "plausible.io": "Plausible", "usefathom.com": "Fathom", "matomo.cloud": "Matomo", "statcounter.com": "StatCounter", "quantserve.com": "Quantcast", "scorecardresearch.com": "Comscore",
    "newrelic.com": "New Relic", "nr-data.net": "New Relic", "sentry.io": "Sentry, error tracking", "bugsnag.com": "Bugsnag, error tracking", "rollbar.com": "Rollbar, error tracking",
    "datadoghq-browser-agent.com": "Datadog browser monitoring", "intercom.io": "Intercom", "intercomcdn.com": "Intercom", "crisp.chat": "Crisp", "drift.com": "Drift", "hs-scripts.com": "HubSpot",
    "hs-analytics.net": "HubSpot", "hubspot.com": "HubSpot", "customer.io": "Customer.io", "braze.com": "Braze", "onesignal.com": "OneSignal", "appsflyer.com": "AppsFlyer", "adjust.com": "Adjust",
    "branch.io": "Branch", "kochava.com": "Kochava", "criteo.com": "Criteo", "criteo.net": "Criteo", "taboola.com": "Taboola", "outbrain.com": "Outbrain", "adroll.com": "AdRoll", "rudderstack.com": "RudderStack",
}

_SERVICES = (
    (r"posthog(?:-js|-node|-python|-react-native|-ruby)?", "PostHog"), (r"@sentry/[\w-]+|sentry-(?:sdk|ruby|rails)|sentry_flutter|getsentry/sentry-go|sentry/sentry(?:-laravel)?", "Sentry, error tracking"),
    (r"mixpanel(?:-browser|-ruby|_flutter|-react-native)?", "Mixpanel"), (r"@amplitude/[\w-]+|amplitude-(?:js|analytics)|amplitude_flutter", "Amplitude"),
    (r"@segment/[\w-]+|analytics-node|analytics-python|segment-analytics-python|analytics-ruby", "Segment"), (r"@hotjar/browser|react-hotjar", "Hotjar, session recording"),
    (r"@fullstory/[\w-]+", "FullStory, session recording"), (r"logrocket(?:-react)?", "LogRocket, session recording"), (r"@microsoft/clarity", "Microsoft Clarity, session recording"),
    (r"@openreplay/tracker|rrweb", "session recording"), (r"react-ga4?|gtag\.js|@next/third-parties|vue-gtag|nuxt-gtag", "Google Analytics"), (r"react-facebook-pixel|facebook-pixel", "Meta Pixel"),
    (r"@bugsnag/[\w-]+|bugsnag", "Bugsnag, error tracking"), (r"rollbar(?:-browser)?", "Rollbar, error tracking"), (r"@datadog/browser-(?:rum|logs)[\w-]*", "Datadog browser monitoring"),
    (r"@intercom/messenger-js-sdk|react-use-intercom|intercom-client", "Intercom"), (r"react-native-appsflyer|appsflyer_sdk", "AppsFlyer"), (r"@braze/[\w-]+", "Braze"),
    (r"firebase_analytics|@react-native-firebase/analytics|firebase-analytics(?:-ktx)?", "Google Analytics for Firebase"), (r"FBSDKCoreKit|facebook-android-sdk|react-native-fbsdk-next", "Meta SDK"),
)
PACKAGES = tuple((re.compile(rf"""(?<![\w@/.-]){pattern}(?![\w/-])"""), label) for pattern, label in _SERVICES)

_HOST = re.compile(r"(?:(?:https?|wss?):)?//([A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)*\.[A-Za-z]{2,24})(?=[:/\"'`\s?#)<\\,;]|$)")
# Names in documents and namespaces that no program ever connects to, and reserved example names.
_NOT_A_DESTINATION = re.compile(r"(?:^|\.)(?:example\.(?:com|org|net)|example|test|invalid|localhost|local|internal|w3\.org|schema\.org|json-schema\.org|schemastore\.org|purl\.org|xmlsoap\.org|"
                                r"schemas\.android\.com|schemas\.microsoft\.com|openxmlformats\.org|apache\.org|gnu\.org|opensource\.org|spdx\.org|creativecommons\.org|mozilla\.org|ietf\.org|"
                                r"github\.com|gitlab\.com|stackoverflow\.com|wikipedia\.org|npmjs\.org|npmjs\.com|yarnpkg\.com|pypi\.org|rubygems\.org|developer\.apple\.com|"
                                r"your-?\w*\.\w+|my-?(?:app|domain|site)\.\w+|acme\.\w+|foo\.\w+|domain\.com|company\.com|yourdomain\.com)$", re.I)
_FILE_SUFFIX = re.compile(r"\.(?:js|ts|tsx|jsx|css|html|json|py|rb|go|java|md|svg|png|vue|php|mjs|xml|yml|yaml|txt|cs|kt)$", re.I)


def hosts_in(text):
    """Lower-case host names of the URLs in a text, without documentation and example hosts."""
    found = []
    for match in _HOST.finditer(text):
        host = match.group(1).lower()
        if match.group().startswith("//") and (match.start() and text[match.start() - 1] not in "\"'`(= "):
            continue
        if not _NOT_A_DESTINATION.search(host) and not _FILE_SUFFIX.search(host) and host not in found:
            found.append(host)
    return found
