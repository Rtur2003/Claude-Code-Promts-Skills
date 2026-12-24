"""Pairs of clauses for document-diff: what must be HIGH, what must at least be reported, and what may never be HIGH.

Each pair runs in both directions inside a small contract with two named parties. All clauses are invented.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_scripts import TempCase, write
from test_workbook_check import load

tool = load("document-diff", "diff_documents")

HIGH, SEEN, SAME = "HIGH", "SEEN", "SAME"  # changes who pays or binds; changes something; says the same in other words
FRAME = {
    "en": ('This Agreement is made between Acme Widgets Ltd. (the "Supplier") and Bolt Trading Ltd. (the "Customer").\n\n1. Scope. The Supplier delivers what the order names.\n2. ', "\n3. Form. The Supplier and the Customer write in English.\n"),
    "tr": ('Bu sözleşme Örnek Yazılım A.Ş. (bundan böyle "Yüklenici" olarak anılacaktır) ile Deneme Ticaret Ltd. Şti. (bundan böyle "Müşteri" olarak anılacaktır) arasında yapılmıştır.\n\n1. Konu. İş, siparişte yazan iştir ve ücreti budur.\n2. ', "\n3. Dil. Yazışma dili Türkçedir.\n"),
    "de": ('Dieser Vertrag wird zwischen der Muster GmbH (nachfolgend "Auftraggeber") und der Probe GmbH (nachfolgend "Auftragnehmer") geschlossen.\n\n1. Gegenstand. Der Auftragnehmer liefert, was in der Bestellung steht.\n2. ', "\n3. Form. Die Sprache des Vertrags ist Deutsch und nicht Englisch.\n"),
}
PAIRS = {
    "en": (
        (HIGH, "The total liability of each party shall not exceed USD 10,000.", "The total liability of the Supplier shall not exceed USD 10,000."),
        (HIGH, "The Supplier shall be liable for direct damages.", "The Supplier shall not be liable for direct damages."),
        (HIGH, "The Supplier is liable for loss caused by gross negligence.", "The Supplier is liable for loss caused by negligence."),
        (SAME, "The Supplier's liability is limited to USD 10,000.", "The liability of the Supplier shall not exceed USD 10,000."),
        (SAME, "In no event shall the Supplier be liable for indirect damages.", "The Supplier shall not be liable for indirect damages."),
        (HIGH, "Neither party shall be liable for loss of profit.", "The Customer shall not be liable for loss of profit."),
        (HIGH, "The Supplier shall indemnify the Customer against all third party claims.", "The Customer shall indemnify the Supplier against all third party claims."),
        (HIGH, "Each party shall indemnify the other party against claims.", "The Customer shall indemnify the Supplier against claims."),
        (SAME, "The Supplier shall indemnify the Customer against all third party claims.", "The Customer shall be indemnified by the Supplier against all third party claims."),
        (SAME, "The Supplier will indemnify and hold harmless the Customer.", "The Supplier shall indemnify and hold harmless the Customer."),
        (HIGH, "Either party may terminate this Agreement by giving at least 90 days' written notice.", "The Supplier may terminate this Agreement by giving at least 90 days' written notice."),
        (SAME, "Either party may terminate this Agreement by giving at least 90 days' written notice.", "This Agreement may be terminated by either party on not less than ninety (90) days' notice in writing."),
        (SAME, "Each party is entitled to terminate this Agreement for material breach.", "Either party may terminate this Agreement for material breach."),
        (SEEN, "The Customer may terminate this Agreement for convenience.", "The Customer may terminate this Agreement for cause."),
        (SEEN, "This Agreement ends after one year unless the parties renew it.", "This Agreement renews for one year unless a party objects."),
        (SAME, "The parties may renew this Agreement for a further year.", "The parties are entitled to renew this Agreement for a further year."),
        (HIGH, "This Agreement is governed by the laws of England and Wales.", "This Agreement is governed by the laws of Germany."),
        (SAME, "This Agreement is governed by the laws of England.", "This Agreement shall be governed by English law."),
        (HIGH, "The courts of London have exclusive jurisdiction.", "The courts of London have non-exclusive jurisdiction."),
        (SAME, "The courts of the State of Delaware shall have jurisdiction.", "The Delaware courts will have jurisdiction."),
        (HIGH, "The Customer shall pay the Supplier each month.", "The Supplier shall pay the Customer each month."),
        (SAME, "The Customer shall pay all invoices within thirty (30) days.", "All invoices shall be paid by the Customer within 30 days."),
        (SAME, "The Customer shall pay all invoices within 30 days.", "The Customer shall pay all invoices no later than 30 days after receipt."),
        (HIGH, "The Customer pays interest of 5% per year on late payments.", "The Customer pays interest of 15% per year on late payments."),
        (HIGH, "The Supplier grants the Customer an exclusive licence.", "The Supplier grants the Customer a non-exclusive licence."),
        (SAME, "The Supplier appoints the Customer as its sole and exclusive distributor.", "The Supplier appoints the Customer as its exclusive distributor."),
        (HIGH, "Each party shall keep the information confidential.", "The Customer shall keep the information confidential."),
        (SAME, "The parties shall keep the information confidential.", "The Supplier and the Customer shall keep the information confidential."),
        (SAME, "The Customer shall not disclose the information.", "The Customer must not disclose the information."),
        (HIGH, "Neither party may assign this Agreement without the prior written consent of the other party.", "The Customer may not assign this Agreement without the prior written consent of the Supplier."),
        (SAME, "Neither party may assign this Agreement without the prior written consent of the other party.", "No party shall assign this Agreement unless the other party has given its prior consent in writing."),
        (HIGH, "All rights in the deliverables belong to the Customer.", "All rights in the deliverables belong to the Supplier."),
        (SAME, "The Supplier retains all rights in its tools.", "The Supplier keeps all rights in its tools."),
        (HIGH, "The Supplier shall insure the goods. The Customer shall collect the goods.", "The Customer shall insure the goods. The Supplier shall collect the goods."),
        (SAME, "The Supplier must deliver the goods to the Customer.", "The Supplier is required to deliver the goods to the Customer."),
        (SAME, "The Supplier's aggregate liability shall in no case be more than the fees paid by the Customer in the last twelve months.", "The aggregate liability of the Supplier is capped at the fees paid by the Customer in the preceding 12 months."),
        (SAME, "Nothing in this Agreement limits liability for death or personal injury.", "This Agreement does not limit liability for death or personal injury."),
        (SEEN, "The Supplier shall not be liable for delays caused by the Customer.", "The Supplier shall not be liable for delays."),
        (HIGH, "The limits in this clause do not apply to wilful misconduct.", "The limits in this clause apply to wilful misconduct."),
        (HIGH, "Each party's liability is unlimited for fraud.", "Each party's liability is limited for fraud."),
        (SAME, "The Customer agrees to indemnify the Supplier from any claim that arises out of its use of the software.", "The Customer shall indemnify the Supplier from any claim arising from its use of the software."),
        (HIGH, "The Supplier shall defend the Customer against infringement claims.", "The Supplier may defend the Customer against infringement claims."),
        (HIGH, "The Supplier shall defend, indemnify and hold harmless the Customer.", "The parties shall defend, indemnify and hold each other harmless."),
        (SAME, "The Customer may terminate this Agreement if the Supplier becomes insolvent.", "If the Supplier becomes insolvent, the Customer may terminate this Agreement."),
        (HIGH, "The Customer may terminate this Agreement if the Supplier becomes insolvent.", "The Supplier may terminate this Agreement if the Customer becomes insolvent."),
        (SAME, "Either party can end this Agreement at any time with 30 days' notice.", "This Agreement can be ended at any time by either party with 30 days' notice."),
        (HIGH, "Either party may terminate this Agreement upon breach that is not cured in 30 days.", "Either party may terminate this Agreement upon breach that is not cured in 30 business days."),
        (SAME, "The term renews automatically for successive periods of one year.", "The term will be automatically renewed for successive one-year periods."),
        (HIGH, "The Customer must object to the renewal at least 60 days before the end of the term.", "The Customer must object to the renewal at least 90 days before the end of the term."),
        (HIGH, "This Agreement shall not renew without the written consent of both parties.", "This Agreement shall renew without the written consent of both parties."),
        (HIGH, "Disputes are settled by arbitration in Geneva.", "Disputes are settled by arbitration in Singapore."),
        (SAME, "This contract is subject to the exclusive jurisdiction of the courts of Dublin.", "The courts of Dublin shall have exclusive jurisdiction over this contract."),
        (SAME, "This Agreement is governed by the laws of the State of New York.", "New York law governs this Agreement."),
        (SAME, "The Supplier may charge the Customer for travel.", "The Supplier is entitled to charge the Customer for travel."),
        (SEEN, "The Customer shall reimburse the Supplier for travel expenses.", "The Supplier shall bear its travel expenses."),
        (SEEN, "Fees are payable in advance.", "Fees are payable in arrears."),
        (SAME, "The Customer shall pay a deposit of EUR 1,500.50.", "The Customer shall pay a deposit of €1,500.50."),
        (SAME, "The Customer must pay without undue delay.", "The Customer must pay promptly."),
        (SAME, "The Customer shall buy the goods only from the Supplier.", "The Customer shall buy the goods exclusively from the Supplier."),
        (HIGH, "During the term the Supplier shall not sell the goods to competitors.", "During the term the Supplier may sell the goods to competitors."),
        (SAME, "The Customer shall not disclose Confidential Information to any third party except as required by law.", "Except as required by law, the Customer shall not disclose Confidential Information to third parties."),
        (HIGH, "The obligations in this clause survive for five years.", "The obligations in this clause survive for two years."),
        (HIGH, "The Customer may share the information with its advisers.", "The Customer may not share the information with its advisers."),
        (HIGH, "The Supplier may assign this Agreement with the consent of the Customer.", "The Supplier may assign this Agreement without the consent of the Customer."),
        (SAME, "The Customer may not assign this Agreement without consent, which shall not be unreasonably withheld.", "The Customer may not assign this Agreement without consent, not to be unreasonably withheld."),
        (HIGH, "The Supplier hereby assigns all intellectual property in the deliverables to the Customer.", "The Customer hereby assigns all intellectual property in the deliverables to the Supplier."),
        (HIGH, "The licence is perpetual and irrevocable.", "The licence is perpetual and revocable."),
        (SAME, "The Supplier grants to the Customer a non-exclusive licence to use the software.", "The Customer is granted a non-exclusive licence to use the software by the Supplier."),
        (HIGH, "The cost of insurance is borne by the Supplier.", "The cost of insurance is borne by the Customer."),
        (HIGH, "Delivery is at the Supplier's risk.", "Delivery is at the Customer's risk."),
        (SAME, "The Customer shall provide access and the Supplier shall install the equipment.", "The Supplier shall install the equipment and the Customer shall provide access."),
        (SAME, "The Supplier has to obtain all permits.", "It is the Supplier's duty to obtain all permits."),
    ),
    "tr": (
        (HIGH, "Taraflardan her biri, 60 gün önceden yazılı bildirimle Sözleşme'yi feshedebilir.", "Yüklenici, 60 gün önceden yazılı bildirimle Sözleşme'yi feshedebilir."),
        (SAME, "Taraflardan her biri, 60 gün önceden yazılı bildirimle Sözleşme'yi feshedebilir.", "Her iki taraf da 60 gün önceden yazılı bildirimle Sözleşme'yi feshedebilir."),
        (HIGH, "Müşteri, Yüklenici'ye aylık 85.000 TL öder.", "Yüklenici, Müşteri'ye aylık 85.000 TL öder."),
        (SAME, "Müşteri, Yüklenici'ye aylık 85.000 TL öder.", "Müşteri, Yüklenici'ye aylık 85.000 TL ödemekle yükümlüdür."),
        (SAME, "Faturalar 30 gün içinde ödenir.", "Faturalar otuz (30) gün içinde ödenecektir."),
        (SAME, "Yüklenici'nin sorumluluğu 100.000 TL ile sınırlıdır.", "Yüklenici'nin sorumluluğu 100.000 TL'yi aşamaz."),
        (HIGH, "Tarafların toplam sorumluluğu 100.000 TL'yi aşamaz.", "Yüklenici'nin toplam sorumluluğu 100.000 TL'yi aşamaz."),
        (SAME, "Müşteri, Yüklenici'nin yazılı onayı olmaksızın Sözleşme'yi devredemez.", "Müşteri, Yüklenici'nin yazılı onayı olmadan Sözleşme'yi devredemez."),
        (HIGH, "Müşteri, Yüklenici'nin yazılı onayı olmaksızın Sözleşme'yi devredemez.", "Müşteri, Yüklenici'nin yazılı onayı olmaksızın Sözleşme'yi devredebilir."),
        (HIGH, "Uyuşmazlıklarda İstanbul Mahkemeleri yetkilidir.", "Uyuşmazlıklarda Ankara Mahkemeleri yetkilidir."),
        (SAME, "Bu Sözleşme'ye Türk hukuku uygulanır.", "İşbu Sözleşme'ye Türkiye Cumhuriyeti hukuku uygulanır."),
        (SEEN, "Sözleşme süre sonunda kendiliğinden sona erer.", "Sözleşme süre sonunda kendiliğinden yenilenir."),
        (HIGH, "Taraflar gizli bilgileri açıklayamaz.", "Müşteri gizli bilgileri açıklayamaz."),
        (HIGH, "Yazılımın tüm mali hakları Müşteri'ye aittir.", "Yazılımın tüm mali hakları Yüklenici'ye aittir."),
        (HIGH, "Nakliye masraflarını Yüklenici karşılar.", "Nakliye masraflarını Müşteri karşılar."),
        (SAME, "Nakliye masraflarını Yüklenici karşılar.", "Nakliye masrafları Yüklenici tarafından karşılanır."),
        (HIGH, "Yüklenici, Müşteri'ye münhasır lisans verir.", "Yüklenici, Müşteri'ye lisans verir."),
        (HIGH, "Taraflar dolaylı zararlardan sorumlu değildir.", "Yüklenici dolaylı zararlardan sorumlu değildir."),
        (HIGH, "Yüklenici dolaylı zararlardan sorumlu değildir.", "Yüklenici dolaylı zararlardan sorumludur."),
        (SAME, "Yüklenici, Müşteri'nin zararlarını tazmin eder.", "Yüklenici, Müşteri'nin zararlarını tazmin edecektir."),
        (HIGH, "Yüklenici, Müşteri'nin zararlarını tazmin eder.", "Müşteri, Yüklenici'nin zararlarını tazmin eder."),
        (SAME, "Müşteri sözleşmeyi 30 gün önceden bildirerek feshetme hakkına sahiptir.", "Müşteri sözleşmeyi otuz gün önceden bildirerek feshedebilir."),
        (HIGH, "Müşteri, sözleşmeyi dilediği zaman feshedebilir.", "Müşteri, sözleşmeyi feshedemez."),
        (SEEN, "Sözleşme taraflarca yazılı olarak uzatılmadıkça sona erer.", "Sözleşme taraflarca feshedilmedikçe aynı süreyle uzar."),
        (HIGH, "Ödemeler fatura tarihinden itibaren en geç 15 gün içinde yapılır.", "Ödemeler fatura tarihinden itibaren en geç 45 gün içinde yapılır."),
        (SAME, "Bedel, Müşteri tarafından peşin olarak ödenir.", "Müşteri bedeli peşin olarak öder."),
        (HIGH, "KDV bedele dahildir.", "KDV bedele dahil değildir."),
        (SAME, "Yüklenici, gizli bilgileri üçüncü kişilere açıklamayacaktır.", "Yüklenici, gizli bilgileri üçüncü kişilere açıklayamaz."),
        (HIGH, "Yüklenici işi alt yükleniciye devredemez.", "Yüklenici işi alt yükleniciye ancak Müşteri'nin yazılı izniyle devredebilir."),
        (SAME, "Uyuşmazlıkların çözümünde İzmir Mahkemeleri ve İcra Daireleri yetkilidir.", "Uyuşmazlıkların çözümünde yetkili mahkeme İzmir Mahkemeleridir."),
        (HIGH, "Kaynak kodun mülkiyeti teslimle birlikte Müşteri'ye geçer.", "Kaynak kodun mülkiyeti Yüklenici'de kalır."),
        (SAME, "Yüklenici bölgede yalnızca Müşteri'ye satış yapar.", "Yüklenici bölgede sadece Müşteri'ye satış yapar."),
        (HIGH, "Vergi ve harçlar Müşteri'ye aittir.", "Vergi ve harçlar Yüklenici'ye aittir."),
        (HIGH, "Yüklenici personelinin sigorta primlerini Müşteri öder.", "Yüklenici personelinin sigorta primlerini Yüklenici öder."),
        (SAME, "Yüklenici gerekli izinleri almak zorundadır.", "Yüklenici gerekli izinleri alır."),
    ),
    "de": (
        (HIGH, "Der Auftraggeber hat dem Auftragnehmer die Vergütung binnen 30 Tagen zu zahlen.", "Der Auftraggeber hat dem Auftragnehmer die Vergütung binnen 60 Tagen zu zahlen."),
        (HIGH, "Der Auftraggeber zahlt 5.000,00 EUR im Monat.", "Der Auftraggeber zahlt 5.500,00 EUR im Monat."),
        (HIGH, "Jede Partei kann den Vertrag mit einer Frist von drei Monaten kündigen.", "Der Auftragnehmer kann den Vertrag mit einer Frist von drei Monaten kündigen."),
        (SAME, "Jede Partei kann den Vertrag mit einer Frist von drei Monaten kündigen.", "Beide Parteien können den Vertrag mit einer Frist von 3 Monaten kündigen."),
        (HIGH, "Der Auftragnehmer darf die Unterlagen nicht weitergeben.", "Der Auftragnehmer darf die Unterlagen weitergeben."),
        (HIGH, "Der Auftragnehmer haftet nur für Vorsatz und grobe Fahrlässigkeit.", "Der Auftragnehmer haftet für Vorsatz und grobe Fahrlässigkeit."),
        (SAME, "Der Auftragnehmer muss die Ware versichern.", "Der Auftragnehmer ist verpflichtet, die Ware zu versichern."),
        (HIGH, "Die Haftung des Auftragnehmers ist auf 10.000 EUR begrenzt.", "Die Haftung des Auftraggebers ist auf 10.000 EUR begrenzt."),
        (SAME, "Der Auftraggeber darf den Vertrag jederzeit kündigen.", "Der Auftraggeber kann den Vertrag jederzeit kündigen."),
        (HIGH, "Gerichtsstand ist Berlin.", "Gerichtsstand ist Hamburg."),
        (SAME, "Es gilt deutsches Recht.", "Es gilt das Recht der Bundesrepublik Deutschland."),
        (SAME, "Die Rechnung ist innerhalb von vierzehn Tagen zu bezahlen.", "Die Rechnung ist innerhalb von 14 Tagen zu bezahlen."),
        (HIGH, "Der Auftragnehmer trägt die Kosten der Lieferung.", "Der Auftraggeber trägt die Kosten der Lieferung."),
        (HIGH, "Der Auftraggeber stellt dem Auftragnehmer die Räume bereit.", "Der Auftragnehmer stellt dem Auftraggeber die Räume bereit."),
    ),
}


class Pairs(TempCase):
    def top(self, language, old, new):
        start, end = FRAME[language]
        write(self.root, {"old.md": start + old + end, "new.md": start + new + end})
        report = tool.apei_report.Report("document-diff")
        tool.Comparison(report, tool.read_document(self.root / "old.md"), tool.read_document(self.root / "new.md"), False).run()
        levels = {f["severity"] for f in report.findings}
        return next((s for s in ("HIGH", "MEDIUM", "LOW") if s in levels), ""), [f["message"] for f in report.findings]

    def judge(self, language):
        for expected, one, two in PAIRS[language]:
            for old, new in ((one, two), (two, one)):
                with self.subTest(old=old, new=new):
                    level, messages = self.top(language, old, new)
                    if expected == HIGH:
                        self.assertEqual(level, "HIGH", messages)
                    elif expected == SEEN:
                        self.assertIn(level, ("HIGH", "MEDIUM"), messages)
                    else:
                        self.assertNotEqual(level, "HIGH", messages)

    def test_english(self):
        self.judge("en")

    def test_turkish(self):
        self.judge("tr")

    def test_german(self):
        self.judge("de")


if __name__ == "__main__":
    unittest.main()
