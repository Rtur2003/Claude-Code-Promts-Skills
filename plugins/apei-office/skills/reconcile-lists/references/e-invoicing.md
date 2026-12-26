# E-invoices: who must send and receive them, and from when

Read this when somebody asks whether an invoice may still be a PDF, or before you build something that sends invoices in one of these countries. Sources were opened on 24 December 2026. Dates in this field move often, and exceptions are many: check the linked page again, and let a tax adviser confirm before anyone relies on it.

**What counts as an e-invoice:** a file with fixed fields that a program can read, such as XML in the European standard EN 16931. A PDF by e-mail is not one, in any of the countries below. A PDF with the XML inside (ZUGFeRD, Factur-X) is one. In Germany the XML part leads when the two differ.

## Dates between businesses

| Country | Must be able to receive | Must send | Format and route |
|---|---|---|---|
| **Germany** | All domestic businesses since 1 January 2025 | From 1 January 2027 with a total turnover above EUR 800,000 in 2026; everybody else from 1 January 2028. The date of the supply counts, not the date of the invoice | EN 16931: XRechnung, or ZUGFeRD from version 2.0.1 without the profiles MINIMUM and BASIC-WL. An e-mail inbox is enough to receive |
| **France** | All businesses since 1 September 2026 | Large and mid-sized companies since 1 September 2026, small and micro companies from 1 September 2027. The same dates hold for reporting sales to consumers and abroad | Only through an approved platform (*plateforme agréée*), for sending, receiving, and reporting |
| **Poland** | Through KSeF since 1 February 2026 | Since 1 February 2026 above PLN 200 million of sales in 2024; all others since 1 April 2026; from 1 January 2027 also those with invoiced sales of up to PLN 10,000 a month | The state system KSeF, format FA(3). An invoice is received when KSeF has given it a number |
| **Belgium** | All businesses liable to VAT, small ones too, since 1 January 2026 | The same businesses from the same day | Structured invoice over the Peppol network |
| **Turkey** | Businesses registered for *e-Fatura* | *e-Fatura* from a turnover of TRY 3 million, or TRY 500,000 for online sales, property, and vehicles, from 1 July of the following year (thresholds of 2022, see below). Whoever is not registered issues *e-Arşiv* invoices: for any amount since 1 January 2026; for simple-method and business-account taxpayers above TRY 3,000, and for any amount from 1 January 2027 | The systems of the tax administration (GİB), through its portal or a licensed provider |
| **EU, across borders** | From 1 July 2030 | From 1 July 2030, for supplies between businesses in different member states, within 10 days after the chargeable event, with a report of each transaction | EN 16931. Countries whose own real-time system existed on 1 January 2024 have until 1 January 2035 to adapt it |

## Exceptions and traps

- **Germany.** Not covered: invoices to consumers, invoices up to EUR 250, tickets, and certain tax-free supplies. Small businesses under § 19 UStG need not send e-invoices, but they must be able to receive them. During 2027 a business below the threshold may still use paper, or a PDF if the recipient agrees. EDI keeps its own transition until the end of 2027.
- **France.** The duty covers invoices between businesses established in France and subject to VAT. A company needs a platform now even if it only receives.
- **Poland.** Invoices to consumers and businesses without a seat or fixed establishment in Poland are outside the duty. From 1 January 2027 a payment between VAT payers has to name the KSeF number, and invoices from cash registers go through KSeF as well. Fines for mistakes are postponed to the end of 2027: the president signed the act in December 2026, according to the press; we did not see it in the law journal.
- **Belgium.** Invoices to private persons are outside the duty, and so are foreign businesses without a fixed establishment there. Reporting in near real time is planned for 2028, but it is not law yet.
- **Turkey.** Two businesses that are both registered must use *e-Fatura* with each other. The turnover limits come from general communiqué no. 535 of January 2022. We found no later change, but the administration's own page could not be opened, so check the limits there. Communiqué no. 598 of 24 November 2026 changes how cash registers issue these documents from 1 January 2027.
- **EU.** Since 14 April 2025 a member state may require e-invoices between its own businesses. So the list of countries grows before 2030.

## What our script does and does not do

`reconcile.py --invoice` checks the arithmetic of a table with invoice lines. It does not read XML invoices and does not check them against EN 16931, XRechnung, FA(3), or any other schema. Use the validator of the country or the platform for that; for Germany the skill [e-rechnung-de](https://github.com/Vanish-pixel/e-rechnung-de) runs the official rules offline.

## Sources

- Germany: [DIHK, 16 December 2026](https://www.dihk.de/de/serviceportal/fuer-gewerbetreibende-unternehmer/recht-regeln-und-sicherheit/e-rechnung-2027-endet-fuer-groessere-betriebe-die-allgemeine-uebergangsfrist--194590), [IHK Stuttgart](https://www.ihk.de/stuttgart/fuer-unternehmen/recht-und-steuern/steuerrecht/steuermeldungen/e-rechnungen-5864496). The official text is the [letter of the finance ministry of 15 October 2024](https://www.ihk.de/blueprint/servlet/resource/blob/6287096/b75ea97a08683f14991b4315c44fee1c/bmf-schreiben-15-10-2024-e-rechnung-data.pdf) (copy at the chambers of commerce), with changes of 15 October 2025. We could not open the ministry's own [questions and answers](https://www.bundesfinanzministerium.de/Content/DE/FAQ/e-rechnung.html)
- France: [tax administration, questions and answers](https://www.impots.gouv.fr/foire-aux-questions-je-decouvre-la-facturation-electronique), [news of 28 September 2026](https://www.impots.gouv.fr/actualite/facturation-electronique)
- Poland: [format, issue, and receipt](https://ksef.podatki.gov.pl/informacje-ogolne-ksef-20/faktura-ustrukturyzowana-i-struktura-logiczna-fa/), [who and from when](https://ksef.podatki.gov.pl/informacje-ogolne-ksef-20/zakres-obowiazkowego-ksef/), [changes on 1 January 2027](https://www.podatki.gov.pl/aktualnosci/ostatni-etap-wdrozenia-ksef-zmiany-od-1-stycznia-2027-r), [press on the postponed fines](https://pro.rp.pl/krajowy-system-e-faktur-ksef/art45649521-prezydent-podpisal-ustawe-kary-za-bledy-w-ksef-odroczone-do-konca-2027-roku)
- Belgium: [who and from when](https://einvoice.belgium.be/en/FAQ/general-questions-b2b), [Peppol, and why a PDF is not enough](https://einvoice.belgium.be/en/article/structured-electronic-invoices-between-companies-are-compulsory-2026), [reporting](https://einvoice.belgium.be/en/FAQ/general-questions-about-e-reporting)
- Turkey: [thresholds, copy at the Istanbul chamber of accountants](https://www.ismmmo.org.tr/dosya/3148/Mevzuat-Dosya/22012022-ebelge-kullanma-zorunlulugu-tarihleri-yeniden-belirlendi.pdf), [*e-Arşiv* from 2026 and 2027, union of chambers](https://www.turmob.org.tr/ekutuphane/Read/9208c1d3-f311-468d-9dd7-0d50a202bd6c), [communiqué no. 598](https://www.turmob.org.tr/arsiv/mbs/resmigazete/33440-vuk-509.pdf)
- EU: [Directive (EU) 2025/516](https://eur-lex.europa.eu/eli/dir/2025/516/oj/eng), [overview by the Commission](https://taxation-customs.ec.europa.eu/taxation/vat/vat-digital-age-vida_en)
