"""TI SBVS320D, September 2024. Pins and board-specific library IDs are separate facts."""
from dataclasses import dataclass

DOCUMENT = "TI TLV755P SBVS320D, pp. 3–6"
SOURCE = "https://www.ti.com/lit/ds/symlink/tlv755p.pdf"
DOCUMENT_SHA256 = "1daed9bcd9d5cb772b2e808f2a824259de88ec115cd3d89a257e7ae853614474"
DBV = "TLV75533PDBVR"
DRV = "TLV75533PDRVR"


@dataclass(frozen=True)
class Package:
    code: str
    footprint: str
    supplier: str | None
    pin_roles: tuple[str, ...]
    jedec_theta: float
    # Only the 3.3 V row at 500 mA. No interpolation to lighter loads.
    dropout_mV: tuple[tuple[int, int], ...] = ((85, 215), (125, 238))

    def pin_map(self):
        return {str(i): role for i, role in enumerate(self.pin_roles, 1)}

    def evidence(self):
        return dict(package=self.code, footprint=self.footprint, pins=self.pin_map(),
                    thetaJA_JEDEC_C_W=self.jedec_theta, dropout500mA_mV=dict(self.dropout_mV),
                    source=DOCUMENT, url=SOURCE, pdfSha256=DOCUMENT_SHA256,
                    scope="3.3 V，结温下限 −40 °C，按上限查压差。JEDEC 示例不能代替本板热阻。")

    def match(self, part):
        identity = part.get("verified")
        if not identity or identity[2] != self.footprint:
            return ["器件身份或封装未确认"]
        issues = []
        if self.supplier and identity[1] != self.supplier:
            issues.append("商城编号应为 " + self.supplier)
        if part.get("maker") not in ("Texas Instruments", "TI", "TI(德州仪器)"):
            issues.append("制造商应为 TI")
        pins, roles = part["pins"], self.pin_map()
        if pins.keys() != roles.keys():
            return issues + ["脚号集合不符，含裸露焊盘"]
        names = part.get("names")
        if names and names != roles:
            issues.append("符号引脚名称与封装表不一致")
        vi = pins[next(n for n,role in roles.items() if role=="IN")]
        vo = pins[next(n for n,role in roles.items() if role=="OUT")]
        if not vi or not vo or len({vi,vo,"GND"}) != 3:
            issues.append("输入、输出与地须有明确且独立的网络")
        expected = {"EN":vi, "GND":"GND", "EP":"GND", "NC":""}
        for n,role in roles.items():
            if role in expected and pins[n] != expected[role]:
                issues.append(f"{n} 脚 {role} 不符合本项接法，预期 {expected[role] or '悬空'}")
        return issues


PACKAGES = {
    DBV: Package("DBV", "SOT-23-5", None, ("IN","GND","EN","NC","OUT"), 231.1),
    # EP is pad 7 in the verified C2861750 footprint. TI labels this pad "Pad".
    DRV: Package("DRV", "WSON-6_L2.0-W2.0-P0.65-TL-EP", "C2861750",
                 ("OUT","NC","GND","EN","NC","IN","EP"), 100.2),
}
