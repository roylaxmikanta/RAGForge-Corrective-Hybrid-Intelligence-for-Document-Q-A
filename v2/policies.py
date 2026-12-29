"""Public notices for the hosted RAGForge service."""
from datetime import date
from html import escape
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from v2.accounts import POLICY_VERSION

policies = APIRouter()
REPO = "https://github.com/roylaxmikanta/RAGForge-Corrective-Hybrid-Intelligence-for-Document-Q-A"
PAGES = {
    "privacy": ("Privacy policy", """
<p>RAGForge lets you ask questions about PDFs and return to your chats. Use it only if you are 18 or older. Keep confidential documents and children's personal information out of the service.</p>
<h2>What the app uses</h2>
<ul>
<li>Your email is a login name. We check its format without verifying the mailbox. The app uses the email during your session and stores a derived lookup key, a random account identifier, password and recovery code hashes, and the version and time of your agreement. We do not ask for a birth date.</li>
<li>When you upload a PDF, we extract its text and discard temporary uploads after processing. We save the extracted text, filenames, page information, questions, replies, citations, chat settings and limited answer diagnostics to show your history and check sources. Feedback is optional.</li>
<li>Recording starts only when you choose the microphone and grant browser access. The server transcribes the clip and discards the recording after processing. Review or remove the transcript before sending. Sent text becomes part of the conversation. Audio playback uses an available local device voice or server speech synthesis.</li>
<li>We use short-lived sessions, CAPTCHA challenges and request counters to protect accounts. Rate limits use hashed identifiers and recent request times in server memory. These records are bounded and clear on restart. Read the <a href="/cookies">cookie policy</a> to manage optional browser storage.</li>
</ul>
<h2>Providers and access</h2>
<p>The hosted app runs on Hugging Face Spaces with a private storage bucket. The host handles network requests, including IP addresses and browser details, under its <a href="https://huggingface.co/privacy">privacy policy</a>. Processing may occur outside your country. Accounts and chats are encrypted on the server. The server holds the key and authorized operators may access data to maintain the service or resolve an issue.</p>
<p>Document ranking, speech and translation run on the hosted service. We do not send your PDFs to a paid model API, use advertising trackers, train models on your chats or sell your data. External links open services with their own policies.</p>
<h2>Control and deletion</h2>
<p>Account records and saved chats remain until you delete them. Removing a PDF leaves earlier questions, answers and cited passages in the chat. Delete the chat to remove its saved record. <a href="/delete-account">Delete your account and all chats</a> using your email and password or recovery code. This signs you out on every device and removes active account records. We cannot promise immediate removal from hosting logs or backup copies controlled by the provider.</p>
<p>Old account migrations use a separate private setup grant. A disabled grant marker can remain to prevent a previously issued link from being used again. To stop further processing, stop using the service and delete your account. See <a href="/about">project and contact details</a> for questions or a request you cannot complete yourself.</p>
"""),
    "terms": ("Terms of service", """
<p>RAGForge is a free document question and answer service for adults aged 18 and over. To register, confirm your age, agree to these terms and consent to the processing described in our <a href="/privacy">privacy policy</a>.</p>
<h2>Accounts and permitted use</h2>
<p>Use your own email and a unique password. Keep your private recovery code safe. We cannot confirm ownership from an email address alone. Do not share access, attempt to access another user's information or disrupt the service.</p>
<p>Upload only material you have permission to process. You keep your rights to your content and authorize us to process and store it to provide this service. Do not submit sensitive records or personal information about children. This service does not offer accounts for children, even with parental permission.</p>
<h2>Check the source</h2>
<p>Search can miss passages. Transcripts, translations and answers may be incorrect. Check the cited PDF pages before relying on an answer. Availability depends on shared hosting capacity. Keep your own copies of important files.</p>
<h2>Ending use</h2>
<p>You may stop at any time and <a href="/delete-account">delete your account</a>. We may restrict access for misuse or security reasons. We will ask for agreement again when these terms materially change. Nothing here limits your mandatory consumer rights.</p>
"""),
    "refunds": ("Refund policy", """
<p>RAGForge charges no fee for accounts, PDF questions, voice features or installing the mobile web app. There is no paid trial, subscription, automatic renewal, checkout or card collection.</p>
<h2>If you see a charge</h2>
<p>We have no RAGForge payments to refund. Check the merchant on your statement and contact the merchant or your payment provider about an unfamiliar charge. Do not post card details or financial records on GitHub.</p>
<p>Your own internet or mobile data charges may apply. <a href="/delete-account">Closing your account</a> is free.</p>
"""),
    "cookies": ("Cookie policy", """
<p>The web and mobile apps use the same site. You can use both with essential storage only. The app does not use advertising or analytics cookies.</p>
<h2>Essential storage</h2>
<ul><li><code>__Host-rf_check</code> links the CAPTCHA to your browser for up to five minutes. A new challenge replaces it. Each challenge allows one submission.</li>
<li><code>__Host-ragforge</code> maintains your signed-in session for up to eight hours. Signing out ends that session. Both cookies are HTTP-only and secure on the hosted site.</li>
<li><code>rf_storage_v1</code> records your storage choice on this device until you change it or clear site data. If you make no choice, optional storage stays off.</li></ul>
<h2>Optional preferences</h2>
<p>If you choose to remember preferences, <code>rf2_theme</code> and <code>rf2_settings</code> store the theme and sidebar layout on this device until you remove them. Selecting essential storage removes both. Your saved chats remain on the server.</p>
<button type="button" class="policy-action" data-storage>Change storage choice</button>
<p>The mobile service worker provides an offline notice. It does not cache your private documents or chats. You can remove the app and clear site data in your browser. This does not delete your account.</p>
"""),
    "about": ("Project and contact details", f"""
<p>RAGForge is an open-source project maintained by Laxmikanta Roy. The hosted web and mobile apps are free to use. Hosting is provided by Hugging Face Spaces.</p>
<h2>Get help</h2>
<p>Use the <a href="{REPO}/issues">project issue tracker</a> for general support and accessibility feedback. Posts are public. Never post your email, documents, screenshots containing account details, password, recovery code or private setup link.</p>
<p>For a private deletion request, use the <a href="/delete-account">account deletion form</a>. It works without signing in. If you cannot use it or need to report a child's data, ask for a private contact channel in the issue tracker without including personal information. Never identify a child publicly.</p>
<h2>Email and subscriptions</h2>
<p>RAGForge sends no email and maintains no mailing list. There is no subscription to cancel. If you follow this project on GitHub, manage those notifications on GitHub.</p>
<p><a href="{REPO}">Source code</a> · <a href="/licenses">Licenses and credits</a></p>
"""),
    "licenses": ("Licenses and credits", """
<p>The interface uses system fonts installed on your device and project artwork. Icon notices are included below. The server uses the CAPTCHA package with its bundled Droid Sans Mono font and digit sounds. The <a href="https://www.apache.org/licenses/LICENSE-2.0">Apache License 2.0</a> applies to Droid Sans Mono.</p>
<p>Uploaded content belongs to its respective owners. Model weights and server software have their own licenses. See the <a href="/about">project repository</a> for the dependency audit.</p>
"""),
}


DESCRIPTIONS = {
    "privacy": "Learn how RAGForge handles PDFs, recordings, accounts and saved chats and how to remove your data.",
    "terms": "Review the age requirement and rules for using RAGForge to search and discuss your documents.",
    "cookies": "Manage optional theme and sidebar storage and learn about the cookies used to sign in to RAGForge.",
    "refunds": "RAGForge has no paid plans or checkout. Learn what to do if you see an unfamiliar charge.",
    "about": "Find RAGForge project details, support on GitHub and links to account deletion and licensing.",
    "licenses": "Credits, copyright and license notices for the RAGForge web and mobile interfaces.",
    "404": "The page could not be found. Return to RAGForge or open the mobile app.",
}


def page_head(title, description):
    return (f'<title>{escape(title)} | RAGForge</title>'
            f'<meta name="description" content="{escape(description)}">'
            '<link rel="icon" href="/static/icon-192.png" sizes="192x192" type="image/png">')


def copyright_line():
    return f'<small class="copyright">© {date.today().year} Laxmikanta Roy</small>'


def policy_response(slug):
    missing = slug == "404"
    if missing:
        title = "Page not found"
        copy = ('<p>The address may be incomplete or the page may have moved.</p>'
                '<p><a href="/">Open RAGForge</a> or <a href="/mobile">use the mobile app</a>.</p>')
    else:
        title, copy = PAGES[slug]
    if slug == "licenses":
        notices = (Path(__file__).parent / "static/notices.txt").read_text(encoding="utf-8")
        copy += "<pre>" + escape(notices) + "</pre>"
    links = "".join(
        f'<a href="/{key}"' + (' aria-current="page"' if key == slug else '') + f'>{label}</a>'
        for key, (label, _) in PAGES.items()
    )
    caption = "Error 404" if missing else f"Effective {POLICY_VERSION}"
    return HTMLResponse(f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
{page_head(title, DESCRIPTIONS[slug])}
<link rel="stylesheet" href="/static/policies.css"><script src="/static/preferences.js" defer></script></head>
<body class="policies"><a href="#policy" class="skip">Skip to content</a>
<header><a href="/">RAGForge</a><a href="/mobile">Mobile app</a>
<button type="button" class="menu-toggle" aria-controls="pageNav" aria-expanded="false">Menu</button></header>
<div class="policy-layout"><nav id="pageNav" aria-label="Policies">{links}<a href="/delete-account">Delete account</a></nav>
<main id="policy"><h1>{title}</h1><p class="revision">{caption}</p>{copy}
<footer><a href="/">Return to RAGForge</a><button type="button" data-storage>Cookie settings</button>
{copyright_line()}</footer></main></div></body></html>""", status_code=404 if missing else 200)


def policy_page(slug):
    async def render():
        return policy_response(slug)
    return render


for name in PAGES:
    policies.add_api_route("/" + name, policy_page(name), methods=["GET"], name=name)
