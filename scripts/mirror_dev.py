#!/usr/bin/env python3
"""Build a guarded static GitHub Pages snapshot of The Green Tank.

The development source remains authoritative. Version 125 Release 60 is pinned
from the verified full backup. Rendered pages and changed public objects are
retained in a checksummed snapshot so a failed development publish cannot block
the mirror. Unchanged public files must still match their approved hashes.
"""

from __future__ import annotations

import gzip
import hashlib
import html
import json
import os
import re
import shutil
import sys
import time
import io
import tarfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse
from urllib.request import Request, urlopen

BASE = "https://the-green-tank.alexiscoderpenguy.chatgpt.site"
BASE_HOST = urlparse(BASE).netloc
PREFIX = "/Thegreentank-deployment-2"
OUT = Path("site")
LOCAL_SOURCE_ROOT = Path(os.environ["GREEN_TANK_MIRROR_LOCAL_SOURCE"]) if os.environ.get("GREEN_TANK_MIRROR_LOCAL_SOURCE") else None
APPROVED = json.loads(Path(__file__).with_name("approved-v125.json").read_text(encoding="utf-8"))
APPROVED_PUBLIC_SHA256 = APPROVED["public_files"]
PREVIOUS_APPROVED = json.loads(Path(__file__).with_name(APPROVED["previous_approved_baseline"]).read_text(encoding="utf-8"))
if any(APPROVED_PUBLIC_SHA256.get(path) != digest for path, digest in PREVIOUS_APPROVED["public_files"].items()):
    raise RuntimeError("Version 125 must preserve every previously approved public object")
if set(APPROVED_PUBLIC_SHA256) - set(PREVIOUS_APPROVED["public_files"]) != {"/research/Who_Collects_the_Rent_Now.pdf"}:
    raise RuntimeError("Version 125 must add only the approved Answers 001 paper")
if any(APPROVED[key] != PREVIOUS_APPROVED[key] for key in ("subspace_release", "subspace_publication_state_hash")):
    raise RuntimeError("Human publication must not modify the machine snapshot")
BACKUP_SHA256 = APPROVED["backup_sha256"]
BACKUP_LABEL = APPROVED["backup_reference"]
SOURCE_SITE_VERSION = APPROVED["source_site_version"]
SOURCE_RELEASE = APPROVED["source_release"]
SOURCE_PUBLICATION_COUNT = APPROVED["source_publication_count"]
SOURCE_COMMIT = APPROVED["source_commit"]

ROUTES = APPROVED["routes"]

BASELINE_LIBRARY_RESEARCH = set(APPROVED["library_research"])

SUBSPACE_ORIGIN = "https://thegreentank2.github.io/Thegreentank-deployment-2/ai/sub-space"
SUBSPACE_CURRENT_RELEASE = APPROVED["subspace_release"]
SUBSPACE_RELEASES = [f"ddsk-v{number:04d}" for number in range(1, int(SUBSPACE_CURRENT_RELEASE.rsplit("v", 1)[1]) + 1)]
SUBSPACE_PUBLICATION_STATE_HASH = APPROVED["subspace_publication_state_hash"]
SUBSPACE_RELEASE_FILES = {
    "README.txt",
    "checksums.sha256",
    "manifest-files.ndjson",
    "manifest.json",
    "modules/index.ndjson",
    "permissions.json",
    "reconstruction/README.txt",
    "reconstruction/routes.json",
    "schemas/module.schema.json",
    "semantic/index.json",
    "source/README.txt",
    "transfer/README.txt",
}
SUBSPACE_PUBLIC_FILES = {
    "/ai/sub-space/latest.json",
    "/ai/sub-space/latest.txt",
    "/ai/sub-space/llms.txt",
    "/ai/sub-space/manifest.json",
    "/ai/sub-space/modules.ndjson",
    "/ai/sub-space/portal-qr.svg",
    "/ai/sub-space/semantic.json",
    "/ai/sub-space/versions.json",
} | {
    f"/ai/sub-space/releases/{release}/{name}"
    for release in SUBSPACE_RELEASES
    for name in SUBSPACE_RELEASE_FILES
}
EXTRA_BASELINE_PUBLIC_FILES = SUBSPACE_PUBLIC_FILES | {
    "/llms.txt",
    "/research/AI_Sub_Space_D_DSK_Design_and_Publishing_Instructions.docx",
    "/research/AI_Sub_Space_D_DSK_Design_and_Publishing_Instructions.pdf",
    "/research/Buddha_Net_Simulator_Standalone.html",
    "/research/NHS_Right_to_Choose_Data_Acquisition_Survey.docx",
    "/simulators/Buddha_Net_Simulator_Standalone.html",
    "/social-technology/pace/pace-community-vehicle-concept.png",
    "/music/red-hot-voodoo-let-me-untie-you.webp",
}
PUBLIC_ASSETS = {"/favicon.svg", "/og.png", "/file.svg", "/globe.svg", "/window.svg"}
EXPECTED_CONTENT_SHA256 = {
    "/music/red-hot-voodoo-let-me-untie-you.webp": "94dc80c69c951d89d0237051e61ae69b138286949b5774a1a4090be3b0935978",
    "/research/Ego_Predictive_Imagination_Detailed_Model_2026-09-30.docx": "59aa2b1c279ad59865a60e2f33750d9cc64e56d8a501f27fc3a18d97a98807a9",
    "/research/Ego_Predictive_Imagination_Detailed_Model_2026-09-30.pdf": "b4b9093f67656c1acac74001e5da83cde2382a975bd3e25fb1194706ba0b5e32",
    "/research/Ego_Simple_Universal_Model_2026-09-30.docx": "5fc04460049f6c3d7bd27a1bef274889c344a837ff21114e0e1c391ba310af9b",
    "/research/Ego_Simple_Universal_Model_2026-09-30.pdf": "2d9b1c567ff7ebbd45627855e91c9a58b51f7e25a7bc907ac4e53225d8a494de",
    "/psy-chology/ego/01-best-possible-guess.webp": "92b3f68bc53ce22879fef588847ddc0a839e070975cf8ae6e4f1e64853108b97",
    "/psy-chology/ego/02-imagination-makes-something-new.webp": "499f56a0f1d923b9133adde758bf9cb0bea230e618895c5170b9ce4e4dd6886c",
    "/psy-chology/ego/03-imagination-can-misfire.webp": "e27b22b9fda9228f8192ebd444ee7417b80f1559a60eb6031dbd0b07194ef021",
    "/psy-chology/ego/04-maths-problem.webp": "1708f0d29bcc285d8c3d2bb77d21e229e4309412213535b3b5da97471b1263b0",
    "/psy-chology/ego/05-wrong-maths-answer.webp": "0660f34a6ed156722cbc53f294cc9f12e100b5bd9803e31cb54d3be593565835",
    "/psy-chology/ego/06-mechanical-problem.webp": "873c1ab18c5ef9b68ac920436de91b78dfeadd60a67b78873b44b13bde549e6d",
    "/psy-chology/ego/07-wrong-repair.webp": "de89f08334ba78bfa0710061a133131d029b0a448897907f8955ccef89405105",
    "/psy-chology/ego/08-cooking-problem.webp": "00171fedcaa9ffd7d344d763d8adde6d807f78c5e79d1cfa9c07368c26dd9318",
    "/psy-chology/ego/09-wrong-cooking-guess.webp": "443e065b71a9de7fe464ff382f61d0afd896627fc8a86e3e95760bfa208cbc6d",
    "/psy-chology/ego/10-cleaning-problem.webp": "ed8d2e9687e834cbb1e9b932de57b3b95ccaca0f1c2f5e3193dddb4dcb5e949e",
    "/psy-chology/ego/11-wrong-cleaning-guess.webp": "e5468d0b45c8f85dfd5ad31378c32be3f059f6df95a24744ec1b7ad4bbe6c820",
    "/psy-chology/ego/12-when-null-is-forbidden.webp": "ff461fe79937d0731b541dd835154f42cb118b3cb7fad708508170eb7a85ade9",
    "/psy-chology/ego/13-when-no-is-not-allowed.webp": "7f45bbf83c29f8cbc2d54bbdcd2bec8294e100a77ad42d32960b2ce6c8250f71",
    "/research/Doctor_Legal_Abilities_and_Duties_v1.docx": "3e1b44698c1613fe2d9e8596152ae20a9474c5d133d27db622a72c68b2b38a56",
    "/research/Doctor_Legal_Abilities_and_Duties_v1.pdf": "8500fadd0888f582ea3e3f45baf444fdc8738a09d11cadd130c57869de0cd674",
    "/research/GP_Obstruction_Treatment_Access_and_Medication_Safety_v1.docx": "742120537207b70058543044c7795261c10d659d6b1b41e123fdd2e89d87a7c6",
    "/research/GP_Obstruction_Treatment_Access_and_Medication_Safety_v1.pdf": "a10077f192edbd3657963a2bd35484779e0371048925c1f2e6327e8262a0921e",
    "/research/Law_and_Policy_in_Medicine_Evidence_Paper_v1.docx": "be248c856ff1af57d59c75c7bd27ff318add2981934f515c3b83c8443d96329a",
    "/research/Law_and_Policy_in_Medicine_Evidence_Paper_v1.pdf": "6af0210722cdfdcfed286d0cb65b887922019e887d434003fb43c4bd6fb6cba9",
    "/research/Law_and_Policy_in_Medicine_Introduction_2026-09-27.txt": "f34c743b978657bc881d88b7f07bc73d50f2ebc546e45c4147c9d12fe6be540b",
    "/research/NHS_Policy_vs_Law_Assessment_v1.docx": "fbeea78f1787933f5a63e881e0c33a0e5c3844709359bd5d34593eb44b0d362a",
    "/research/NHS_Policy_vs_Law_Assessment_v1.pdf": "55e828dc97922172735cb03f292bf38bdbfdd4391794e81c94a683a84dc36da0",
    "/research/PRE_ENABLER_Concept_Paper_v3_0.docx": "41f5d731a0ebd57cf5f303a6e2f2628d8425b1425ae6c7c0a2e5854e71eee8a5",
    "/research/PRE_ENABLER_Concept_Paper_v3_0.pdf": "15ac04b42b43bf7b2f61476e5950f6d2830b4e2fcf29fc487a20d451ddf3e9c8",
    "/research/PRE_ENABLER_Following_Introduction_Context_2026-09-27.txt": "d4940c796d1a16462fc8663515b81e9ca6312a86c1f6adedd0efe63330efe9f5",
    "/research/PRE_ENABLER_Form_Pack_PE1_v1_0.docx": "0174a5b94d06ebdb1fa7b694aff551206d1b5187622b03690c8ff74bb9b5811e",
    "/research/PRE_ENABLER_Form_Pack_PE1_v1_0.pdf": "bb1f386b5ddad68b329361972bb21b19f6b30a36644c65c551c0dd4c8376d7dd",
    "/research/PRE_ENABLER_Interagency_Architecture_Introduction_v1_0.docx": "76e9828b1e6147b4c3a5d137584e3dad8ec9c6e3d766bc2c813805ba467cabe2",
    "/research/PRE_ENABLER_Interagency_Architecture_Introduction_v1_0.pdf": "fdca50aea7d24687d92d4e0f8eb3cca7f9e19e82edab1d8596d583ada2e58e01",
    "/research/Patient_Legal_Standing_Against_NHS_Policy_v1.docx": "4f72eb619534e3a32f187c006aab09dd6daae1a454465e1d6b0b9800ab62a173",
    "/research/Patient_Legal_Standing_Against_NHS_Policy_v1.pdf": "799212bed105a6d48f8290250da9f24d14ad5b30a2def51efe572b9bb261a6a6",
    "/research/A_Call_for_Legalisation_of_Cannabis_Through_the_NHS_2026-09-28.docx": "6192db1714fe67a2f754f6d3f26ce7a9fdc900e7394f1ea40774f67dc9a27ea1",
    "/research/A_Call_for_Legalisation_of_Cannabis_Through_the_NHS_2026-09-28.pdf": "2e44610ecd7ea8c62f0c166a3ec0ccd4239d98f561308eaa698f3649d0ea068c",
    "/research/A_Call_for_Legalisation_of_Cannabis_Through_the_NHS_Supplement_Appendices_A-C_2026-09-29.docx": "f811e05cb37a20949bb7bb193fbffd44c6dcc0786ff749ca0a56f7e18134c18b",
    "/research/A_Call_for_Legalisation_of_Cannabis_Through_the_NHS_Supplement_Appendices_A-C_2026-09-29.pdf": "163292c83a5630ac3bf3a5326c12255104889b08f867111e92d84596fe141226",
    "/research/Emotioning_OED_Evidence_Submission_2026-09-20.docx": "81ddecc88f22cefa21b626b61379edc4db1fd94bb75134bb9818aa4d2f8cda90",
    "/research/Emotioning_OED_Evidence_Submission_2026-09-20.pdf": "42a91200807de3658d3c90a5832565f245582da9b69f19eb93a7a09636c3c5b4",
    "/llms.txt": "3ab55acf4b6b9cbcc24958b66a054eb68450da94135ded94ab5a3bf184bd052a",
    "/research/AI_Sub_Space_D_DSK_Design_and_Publishing_Instructions.docx": "3fde296c1c4761437088b81364d1bcb3e5fe4caedc316c685e95dcf6a1630ff2",
    "/research/AI_Sub_Space_D_DSK_Design_and_Publishing_Instructions.pdf": "68e7df20d6e7fd24a4f736821c170ce19b01920b42bb83aad4d287838d5913cf",
    "/research/National_PACE_Resilience_Service_Proposal.docx": "7208fb1d6f85b58e35861c5bfb873591139af8cc30236abefdf95671fd11564d",
    "/research/National_PACE_Resilience_Service_Proposal.pdf": "0e0bcd00d857535b94652718e6198ef639c401e3f87707c4fb42ef82532024b8",
    "/social-technology/pace/pace-community-vehicle-concept.png": "1f2d4dfa804c1c921d31d91de6acc929a02a1725a5ca0a680c5d1aaa6ddc64f3",
    "/research/NHS_Interim_Needs_and_Adjustments_Certificate_Policy_Proposal_2026.docx": "e7e041c26691f0a9891a2b6100bc79e5af36395c3304cc5234b9d20f2607b94c",
    "/research/MP_Public_Duty_Second_Jobs_Transparency_and_Recall_Operational_Reference.docx": "a4c3ef94092bfd2ce108f85db79e9ea846cddfcaee9de9c5c67591ef2d562a0e",
    "/research/MP_Public_Duty_Second_Jobs_Transparency_and_Recall_Operational_Reference.pdf": "0105494be8a1c37d3c17f6f521ca303a9bab21958035dae410609206548aa4b7",
    "/research/Alex_Anderson_The_Democratic_Centre_As_A_Shared_Civic_Space.docx": "bdcb7dc3b65b21d5776dab6f211f7903660bb6f5f963f1f63b295f9eeb403f47",
    "/research/Alex_Anderson_The_Democratic_Centre_As_A_Shared_Civic_Space.pdf": "f0dc594a80c265b8e60af4b9131527d16aba06a00085216887bee628f3dd161b",
    "/research/CL17_Emission_Transitive_Emission_Matrix.xlsx": "85a25fdc985b22976b403aa2a115fc1f42f30d861ee2781add62ad4458859ad2",
    "/research/CL17_Emission_Transitive_Emission_Ongoing_Study.docx": "3b01b578d3c1f037d6c6bcdb7d1dc6ef122f67e14aec451e48b597d34014ec23",
    "/research/CL17_Emission_Transitive_Emission_Ongoing_Study.pdf": "bf4d3c75e2174aeb197d56675500eefb75edbba48dd0c278d9b4593f927d6538",
    "/research/CL17_Emission_Transitive_Emission_Research_Package_2026-09-13.zip": "be0f521261e32d20f8ac23ffb8331de68711488e68fceab7ad68455242693cab",
    "/research/CL17_Supplemental_Interactive_Systems.xlsx": "db30f3faaf17dd7130325447b00770aac48bafc4346a92fcf8743a7010db6dae",
    "/research/CL17_Supplemental_Investigations.docx": "45a50253a941d627552d1abef8200a24e1d905060b91bb199d8b9152b735e8b0",
    "/research/CL17_Supplemental_Investigations.pdf": "e3e5b93ae4c46617f9ca6903178f15c054eb668efce01e42114d72128088b6b1",
    "/research/Emission_Transitive_Emission_Evidence_Review.docx": "eea783e0c7651d594d5d3fb2247da302c33bab46ac8e6c982ccab32587241f07",
    "/research/Emission_Transitive_Emission_Evidence_Review.pdf": "23ff5019fe47a6ff75bcac5f4e6ed31014335fb64182a7c7033b543f3fe69ec7",
    "/research/Corporate_Manslaughter_UK_Draft.docx": "98b52a98ec087adc7603adc1f7a4a48a6d0e545ae6becd68030117514503598b",
    "/research/Corporate_Manslaughter_and_Corporate_Homicide_Act_2007.pdf": "98fa2361402ec919654298f8be4233d4f06fc44cb6f420b229b56890f6e04b9a",
    "/research/Corporate_Manslaughter_Act_2007_Explanatory_Notes.pdf": "e0af0933e5c1485d4c292f70d1fee4d5c650f28e7cfe258bdee4e315e0f7be4e",
    "/research/Affordable_Modular_Homes_and_Electric_Mobility_2026_Clear_Prices_v22.pptx": "3cfd6e8892bdd258280cbaeb05b2db5a49d118d2b36a39eb45f099c6770b3948",
    "/research/Affordable_Modular_Homes_and_Electric_Mobility_2026_Clear_Prices_v22.pdf": "f03b4459f0b14a138f6bbbcd6066fa069cc11348260b2f0293ac76fdf697523f",
    "/research/Affordable_Modular_Homes_and_Electric_Mobility_2026_Clear_Prices_v22_Transcript.txt": "a1ee5b764631e4c944a5b4030df8f94b66e9e544f3f85076f90b1e09832d30bf",
    "/research/The_Family_Centre_Before_Now_After_September_2026.pptx": "aa686d8ec321648aa90771eb3a9f40c5973d61e045725dbc4b8198586db482b3",
    "/research/Section_106_Coordinated_Cross_Agency_Covering_Letter_2026-09-22.pdf": "f94148f8adb79b215b54a2b4369070d6d8efafe775a0e779a37e9d8dd7976104",
    "/research/Section_106_Cross_Agency_Combined_Investigation_2026-09-22.pdf": "304a653f6ede7382675fbdcfeebfd443c0928758e8b6c93ee71683a1eb238bc4",
    "/finances/family-centre/slides/slide-1.webp": "d23f090ffc3738e4c965d2f616317089989b410f99ebf2f3b047fa94036e3a9c",
    "/finances/family-centre/slides/slide-2.webp": "572cdd70f6d795847483315df45b8cfaa921ad77b29b736e4f45b5d1d5522b84",
    "/finances/family-centre/slides/slide-3.webp": "e5d5538008f46c4aed8cd3c54e685a53b5a30eb8f060c907690a288428736dbb",
    "/finances/family-centre/slides/slide-4.webp": "cae3e446f02f466471e68dbe78db5f28b5e8766a5ce5d6536676dd7ad592adfd",
    "/finances/family-centre/slides/slide-5.webp": "eea5ab626d8fd3efac356e05f97ba3799dc4ec8d76cf283ae862ba0e063c972b",
    "/finances/family-centre/slides/slide-6.webp": "2acb3bac78f1ca340f98330fc055edc991bb08b87f90df87dc4419da5b4064e3",
    "/finances/family-centre/slides/slide-7.webp": "4daf3a513dddfa7c4120f8fff417a6c692f277761f5380974f43a67d115a4414",
    "/finances/family-centre/slides/slide-8.webp": "e25cb864f7853e4c555bf2b226c521579e26e21985ed871f6ad9da106f60bc15",
    "/finances/family-centre/slides/slide-9.webp": "9d16439bd422425e72e506065878e9a45436fdace93490423117d27081bb438d",
    "/finances/family-centre/slides/slide-10.webp": "4a7aae61beb4e9a58ee4410b52f080467eb34b9cc10af00b5b2c8396aba9f8c3",
    "/finances/family-centre/slides/slide-11.webp": "2d0fdef9161721be8e7a400ec07df93a2226616e0e0aa2e046e05ebdcf6cdc64",
    "/finances/family-centre/slides/slide-12.webp": "b1ed9bd34015759853e4172bde17a15b0ae9f80cb11dcf3c505091b7641c04b9",
    "/finances/family-centre/slides/slide-13.webp": "8f2a4dd4ddf2e95b540e07eca965ce31e9042d4450324402b3c9af055995f8e2",
    "/finances/family-centre/slides/slide-14.webp": "db1fb0538d810b68f31c98e65022e2da3314f5b90d7c5642fce475dfe1eda62f",
    "/finances/family-centre/slides/slide-15.webp": "14187af189fabb43334ee79701f49f3e2318f7716c3fdc382f1394fc555a918f",
    "/finances/family-centre/slides/slide-16.webp": "b2a914e2e473d463a9af4eac9ea385524be3eefe14b6f5c26de620799a51df14",
    "/finances/family-centre/slides/slide-17.webp": "bb5c88cb8013233dde4285de9470c119ccbde860601d9e933f12c62e8c5afc4b",
    "/finances/family-centre/slides/slide-18.webp": "7f45318d24b682201f10af95eb58728c1f017338a3628b99b2b79eacb5e2d3d5",
    "/solutions-now/slides/slide-1.webp": "2ec473d54e721e0a4782b6690236c737b9af3c528aef27ccbfc064bff792f900",
    "/solutions-now/slides/slide-2.webp": "2d3c4ca9f35a8b27628f123f1d9d5f3f80a062c27c90c267d1fc4a6c4e62caf7",
    "/solutions-now/slides/slide-3.webp": "c96a27d5501eb409a1bb2484fb6062ba87cfc27d54bd6df2952375cee171b83c",
    "/solutions-now/slides/slide-4.webp": "a6626ac700695bd2147e092240a3a0ee90263e886bfa3c2ec7fff138fb2e0764",
    "/solutions-now/slides/slide-5.webp": "2448c6ac6b55ba576aed1c42058c73646245d22aea667eceb84c5ddedc93c7b3",
    "/solutions-now/slides/slide-6.webp": "3f7ad079268fcff3a24c7946c240a1b3cda286613cca7b7054cf08b44468c246",
    "/solutions-now/slides/slide-7.webp": "76157ce48674dc50b605bfa704bd71bf4e7a04de2a4de4acd45595936789fd5f",
    "/solutions-now/slides/slide-8.webp": "5833bd29099a4507f1443dbace68c1265cc6636ab880975c6403595ebf10394c",
    "/solutions-now/slides/slide-9.webp": "c19fddd00207e71e21f28a5be01293a02399daef8b342d2137afd66857df4a3b",
    "/solutions-now/slides/slide-10.webp": "d83f4c15c38efd9586244e9abdcbc1cfc95902cb0ea30879413acef1258d90c8",
    "/solutions-now/slides/slide-11.webp": "8ac0e2ef609428810162b4c18e32c4300f4ca371e0ab3c770a8cd39370c9bf6f",
    "/solutions-now/slides/slide-12.webp": "ca4c8343b888cb3e03b71be19d5058b2468784380a876ca024dd762d4abcd905",
    "/solutions-now/slides/slide-13.webp": "f3582ebe03c9f30a233300c802a65e5ccf032a03ed7950aa2f269f67704385a8",
    "/solutions-now/slides/slide-14.webp": "56705e0a588d4546d7cb3a9a0a964da530f2743e83730b4ca8329a639d81d35c",
    "/solutions-now/slides/slide-15.webp": "47d50989367866525950b3ec0c16b7ae5a43d52ff6c6adcd274b3f8cb70aee6d",
    "/solutions-now/slides/slide-16.webp": "ae764f7da75d0d85f90d9d900c25cc921d8037c6016442f489c8d21e2bebb3b6",
    "/solutions-now/slides/slide-17.webp": "aa5e91bfdad9a43dce2fad8e0d6f0f317f5d613a36be0542f7303fe3fecbd9d9",
    "/solutions-now/slides/slide-18.webp": "dfbc1ae429c84da09922e7e0719fb6909868876be98224fa1429502ee4e8d871",
    "/solutions-now/slides/slide-19.webp": "7b80a3d49bbc07f2836ad1505f99ced89ff38fd3a625976ff04b145dab728389",
    "/solutions-now/slides/slide-20.webp": "dc012381bda0254915470602dac8438daab640c80572c1994b1de42bc5acbfb2",
    "/solutions-now/slides/slide-21.webp": "e15ded0295aa9134d8786886ae6be540dc21635d69d7d4b9cb0e1bd6119cb945",
    "/solutions-now/slides/slide-22.webp": "16d1f40e41b85a6cf78d4302727b49adc85f466c97962b3b08105c7d46faca2e",
    "/solutions-now/slides/slide-23.webp": "ba7e45630abc2742564d425b1b66f5717f22a8cfa9cce8a2675238f2b00ad1a7",
    "/solutions-now/slides/slide-24.webp": "92ce994be8f261ec918cd200e8a3081eb95e6a2d83b08386d8a0e38067e724e1",
    "/solutions-now/slides/slide-25.webp": "5c3735566bd5469a6d026cf2a0094e9fdcc965c4fa5a9a08f3340cd2f27e43ed",
    "/solutions-now/slides/slide-26.webp": "6fd3a75a296c72fc01baab6941002106706e9af075b69cf37ec475d6780b2abc",
    "/solutions-now/slides/slide-27.webp": "9f4b00a3d952b802d27fa9a804cef604ae69501ecc51785dbee1c8f17fd184bc",
    "/solutions-now/slides/slide-28.webp": "f42dd62c5a86c9e8aa1c597489902d25df6a626b0bd849d2062b2c5985b6d5b1",
    "/solutions-now/slides/slide-29.webp": "b4b9a96538b1b056c5f694ec164f75fab73e6cd46aaf9131f0eb4715b6010c47",
    "/solutions-now/slides/slide-30.webp": "6b54250569ecebc733a705a978866729b5d63fb8f5c10bc93c7d5e2dac1b8131",
    "/solutions-now/slides/slide-31.webp": "92ad34b9b75b2b13a39f701dfa6bbbcd2e1fea6f85563c297ffc685efce7ca42",
    "/solutions-now/slides/slide-32.webp": "5073388b2b697aecfc6bb7f6536b89c05e9bc8b0ad4579c710a366a0a63aa04f"
}
SOLUTION_SLIDES = {f"/solutions-now/slides/slide-{index}.webp" for index in range(1, 33)}
FAMILY_CENTRE_SLIDES = {f"/finances/family-centre/slides/slide-{index}.webp" for index in range(1, 19)}
RAINWATER_SLIDES = {f"/climate-technology/rainwater-climate-and-rights/slides/slide-{index}.webp" for index in range(1, 24)}
FASHION_POSTER_FILES = {
    "/fashion-police/devon-retro-fashion-wanted.webp": "c68851ed2130b5c0dccc5a487d935eb8aeb5a13679dbbfa7dc0c3419a01daa9b",
    "/fashion-police/devonshire-fashion-comeback.webp": "59af3b7df54d312e4c02b310e550db817e908feeedbc13f87ee9be312239e194",
    "/fashion-police/tigger-family-wellies-sighting.webp": "0b52e812b552d112d3ad9a21a2db2c2e7ecbc4386f1732d780ac239143db96a2",
    "/fashion-police/wheely-shoes-wanted.webp": "ae8fc7a1ab623c55c1707435da7e6e5ad065aac8fcd6cd26635fe470410dba13",
    "/fashion-police/light-up-disco-wanted.webp": "aed236540ec396d917b8ddcea5f7cf889bbd3e21652ebe8a4db9c4a1bfa73ca0"
}
EGO_IMAGE_FILES = {
    "/psy-chology/ego/01-best-possible-guess.webp": "92b3f68bc53ce22879fef588847ddc0a839e070975cf8ae6e4f1e64853108b97",
    "/psy-chology/ego/02-imagination-makes-something-new.webp": "499f56a0f1d923b9133adde758bf9cb0bea230e618895c5170b9ce4e4dd6886c",
    "/psy-chology/ego/03-imagination-can-misfire.webp": "e27b22b9fda9228f8192ebd444ee7417b80f1559a60eb6031dbd0b07194ef021",
    "/psy-chology/ego/04-maths-problem.webp": "1708f0d29bcc285d8c3d2bb77d21e229e4309412213535b3b5da97471b1263b0",
    "/psy-chology/ego/05-wrong-maths-answer.webp": "0660f34a6ed156722cbc53f294cc9f12e100b5bd9803e31cb54d3be593565835",
    "/psy-chology/ego/06-mechanical-problem.webp": "873c1ab18c5ef9b68ac920436de91b78dfeadd60a67b78873b44b13bde549e6d",
    "/psy-chology/ego/07-wrong-repair.webp": "de89f08334ba78bfa0710061a133131d029b0a448897907f8955ccef89405105",
    "/psy-chology/ego/08-cooking-problem.webp": "00171fedcaa9ffd7d344d763d8adde6d807f78c5e79d1cfa9c07368c26dd9318",
    "/psy-chology/ego/09-wrong-cooking-guess.webp": "443e065b71a9de7fe464ff382f61d0afd896627fc8a86e3e95760bfa208cbc6d",
    "/psy-chology/ego/10-cleaning-problem.webp": "ed8d2e9687e834cbb1e9b932de57b3b95ccaca0f1c2f5e3193dddb4dcb5e949e",
    "/psy-chology/ego/11-wrong-cleaning-guess.webp": "e5468d0b45c8f85dfd5ad31378c32be3f059f6df95a24744ec1b7ad4bbe6c820",
    "/psy-chology/ego/12-when-null-is-forbidden.webp": "ff461fe79937d0731b541dd835154f42cb118b3cb7fad708508170eb7a85ade9",
    "/psy-chology/ego/13-when-no-is-not-allowed.webp": "7f45bbf83c29f8cbc2d54bbdcd2bec8294e100a77ad42d32960b2ce6c8250f71"
}
USER_AGENT = "TheGreenTank-GitHub-Mirror/3.0-v92-backup-guard"
ATTR_URL_RE = re.compile(r'''(?P<attr>href|src)=(?P<q>["'])(?P<url>[^"']+)(?P=q)''', re.I)
SCRIPT_RE = re.compile(r"<script\b[^>]*>.*?</script\s*>", re.I | re.S)
SCRIPT_PRELOAD_RE = re.compile(r"<link\b(?=[^>]*\bas=[\"']script[\"'])[^>]*>", re.I | re.S)
MODULE_PRELOAD_RE = re.compile(r"<link\b(?=[^>]*\brel=[\"']modulepreload[\"'])[^>]*>", re.I | re.S)
CLOUDFLARE_CHALLENGE_RE = re.compile(
    r'<script\b[^>]*>'
    r'(?=(?:(?!</script\s*>)[\s\S])*(?:__CF\$cv\$params|challenge-platform/scripts/jsd/main\.js))'
    r'(?:(?!</script\s*>)[\s\S])*</script\s*>',
    re.I,
)
CSS_URL_RE = re.compile(r"url\((?P<q>[\"']?)(?P<url>[^)\"']+)(?P=q)\)", re.I)

MONKEY_BANANA_SCRIPT = r"""
(() => {
  const facts = [
    ["Banana", "Yes—if it is ripe and safe for you."],
    ["Pepper", "Possibly. It is food, but it is still a pepper."],
    ["Squash", "Possibly—after preparing it as squash."],
    ["Melon", "Possibly. Check the fruit, not only the name."],
    ["Passionfruit", "Possibly. Its name describes a variety, not its identity."],
    ["Shallot", "Possibly—but expect an onion relative, not dessert."],
    ["Electrical connector", "No. It carries electrical signals, not lunch."],
    ["Computer storage", "No. Save a file on it; do not serve it for pudding."],
    ["Single-board computer", "No. It computes; it is not produce."],
    ["Telephone", "No—unless somebody has handed you an actual banana as a joke."]
  ];
  const cards = [...document.querySelectorAll(".banana-card")];
  const allButton = document.querySelector(".banana-check-intro > button");
  const opened = new Set();

  function render(index, show) {
    const card = cards[index];
    const answer = card?.querySelector(".banana-card-answer");
    if (!card || !answer) return;
    card.classList.toggle("is-open", show);
    card.setAttribute("aria-expanded", String(show));
    answer.innerHTML = show
      ? "<small>Actually</small><strong>" + facts[index][0] + "</strong><em>" + facts[index][1] + "</em>"
      : "<small>Actually</small><strong>Tap to check</strong>";
    if (show) opened.add(index); else opened.delete(index);
  }

  function updateAllButton() {
    if (!allButton) return;
    const allOpen = opened.size === cards.length;
    allButton.innerHTML = (allOpen ? "Hide the answers" : "Would you eat it?") +
      '<span aria-hidden="true">' + (allOpen ? "↑" : "?") + "</span>";
  }

  cards.forEach((card, index) => {
    card.addEventListener("click", () => {
      render(index, !opened.has(index));
      updateAllButton();
    });
  });

  allButton?.addEventListener("click", () => {
    const show = opened.size !== cards.length;
    cards.forEach((_, index) => render(index, show));
    updateAllButton();
  });
})();
"""

SOLUTIONS_EVIDENCE_SCRIPT = r"""
(() => {
  const viewer = document.querySelector(".solution-slide-viewer");
  const currentFigure = viewer?.querySelector(".solution-current-slide");
  const currentAnchor = currentFigure?.querySelector("a");
  const currentImage = currentFigure?.querySelector("img");
  const currentCaption = currentFigure?.querySelector("figcaption");
  const title = viewer?.querySelector("#slide-viewer-title");
  const topline = viewer?.querySelector(".solution-viewer-topline .eyebrow");
  const controls = [...(viewer?.querySelectorAll(".solution-viewer-controls button") || [])];
  const indexButtons = [...(viewer?.querySelectorAll(".solution-slide-index button") || [])];
  const sourceFigures = [...document.querySelectorAll(".solution-all-slides figure")];
  let current = 0;

  if (!viewer || !currentAnchor || !currentImage || !currentCaption ||
      !title || controls.length !== 2 || indexButtons.length !== sourceFigures.length) return;

  function show(index, scroll = false) {
    current = Math.max(0, Math.min(sourceFigures.length - 1, index));
    const sourceFigure = sourceFigures[current];
    const sourceAnchor = sourceFigure.querySelector("a");
    const sourceImage = sourceFigure.querySelector("img");
    const sourceLink = sourceFigure.querySelector("figcaption a");
    const itemTitle = indexButtons[current].querySelector("strong")?.textContent?.trim() || "";
    if (!sourceAnchor || !sourceImage) return;

    currentAnchor.href = sourceAnchor.href;
    currentAnchor.setAttribute("aria-label", `Open slide ${current + 1} full size: ${itemTitle}`);
    currentImage.src = sourceImage.src;
    currentImage.alt = `Slide ${current + 1} of ${sourceFigures.length}: ${itemTitle}. Open the full-size slide for every displayed price, table, calculation and qualification.`;
    title.textContent = itemTitle;
    topline.textContent = `Complete evidence deck · slide ${current + 1} of ${sourceFigures.length}`;

    indexButtons.forEach((button, indexNumber) => {
      const selected = indexNumber === current;
      button.classList.toggle("is-current", selected);
      if (selected) button.setAttribute("aria-current", "true");
      else button.removeAttribute("aria-current");
    });
    controls[0].disabled = current === 0;
    controls[1].disabled = current === sourceFigures.length - 1;

    currentCaption.querySelector(".mirror-source-listing")?.remove();
    if (sourceLink) {
      const link = document.createElement("a");
      link.className = "mirror-source-listing";
      link.href = sourceLink.href;
      link.target = "_blank";
      link.rel = "noreferrer";
      link.textContent = "Open the pictured Alibaba listing ↗";
      currentCaption.append(link);
    }
    if (scroll) viewer.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  controls[0].addEventListener("click", () => show(current - 1, true));
  controls[1].addEventListener("click", () => show(current + 1, true));
  indexButtons.forEach((button, index) => button.addEventListener("click", () => show(index, true)));
  window.addEventListener("keydown", event => {
    if (event.key === "ArrowLeft") show(current - 1);
    if (event.key === "ArrowRight") show(current + 1);
  });
  show(0);
})();
"""

FAMILY_CENTRE_SCRIPT = r"""
(() => {
  const viewer = document.querySelector(".family-centre-viewer");
  const controls = [...(viewer?.querySelectorAll(".family-centre-viewer-controls button") || [])];
  const indexButtons = [...(viewer?.querySelectorAll(".family-centre-slide-index button") || [])];
  const title = viewer?.querySelector("#family-centre-viewer-title");
  const topline = viewer?.querySelector("header .eyebrow");
  const anchor = viewer?.querySelector(".family-centre-current-slide > a");
  const image = anchor?.querySelector("img");
  const fullSizeLink = viewer?.querySelector(".family-centre-current-slide figcaption a");
  let current = 0;

  if (!viewer || controls.length !== 2 || indexButtons.length !== 18 ||
      !title || !topline || !anchor || !image || !fullSizeLink) return;

  const firstSlidePath = image.getAttribute("src") || "";
  const slidePath = index => firstSlidePath.replace(/slide-\d+\.webp$/, `slide-${index + 1}.webp`);

  function show(index, scroll = false) {
    current = Math.max(0, Math.min(indexButtons.length - 1, index));
    const itemTitle = indexButtons[current].querySelector("strong")?.textContent?.trim() || "";
    const path = slidePath(current);

    title.textContent = itemTitle;
    topline.textContent = `Read here · slide ${current + 1} of ${indexButtons.length}`;
    anchor.href = path;
    anchor.setAttribute("aria-label", `Open slide ${current + 1} full size: ${itemTitle}`);
    image.src = path;
    image.alt = `Slide ${current + 1} of ${indexButtons.length}: ${itemTitle}`;
    fullSizeLink.href = path;

    indexButtons.forEach((button, buttonIndex) => {
      const selected = buttonIndex === current;
      button.classList.toggle("is-current", selected);
      if (selected) button.setAttribute("aria-current", "true");
      else button.removeAttribute("aria-current");
    });
    controls[0].disabled = current === 0;
    controls[1].disabled = current === indexButtons.length - 1;
    if (scroll) viewer.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  controls[0].addEventListener("click", () => show(current - 1, true));
  controls[1].addEventListener("click", () => show(current + 1, true));
  indexButtons.forEach((button, index) => button.addEventListener("click", () => show(index, true)));
  window.addEventListener("keydown", event => {
    if (event.key === "ArrowLeft") show(current - 1);
    if (event.key === "ArrowRight") show(current + 1);
  });
  show(0);
})();
"""


RAINWATER_SCRIPT = r"""
(() => {
  const viewer = document.getElementById('rainwater-presentation');
  if (!viewer) return;
  const titles = ["Rainwater", "The proposal: store some roof rain for useful work", "Gas from a bottle; water from an open surface", "A lake is an open water store", "UK climate: observed warming and variable rainfall", "UK seasonal high / low averages, 2011–2018", "UK seasonal high / low averages, 2019–2025", "UK rainfall year by year, 2011–2025", "Summer rain varies sharply from year to year", "Global mean temperature, 2006–2025", "Global temperatures rise across the 20-year series", "Independent climate sources agree on the warming trend", "El Niño raises global heat but does not set UK summer rain", "AMOC: a measured weakening signal with large uncertainty", "What the proposed reserves could actually do", "Small and medium tanks people can inspect", "Large storage exists, with different forms and costs", "Which England rules can apply to rainwater storage?", "Drinking, toilets and the mains need different checks", "Written contacts: England and a Mid Devon example", "Fire planning and the other UK nations", "Questions to ask after the facts", "Evidence, replies and the reader’s own judgement"];
  const buttons = [...viewer.querySelectorAll('.rainwater-slide-index button')];
  const controls = [...viewer.querySelectorAll('.rainwater-viewer-controls button')];
  const image = viewer.querySelector('.rainwater-current-slide img');
  const links = [...viewer.querySelectorAll('.rainwater-current-slide a')];
  const heading = viewer.querySelector('#rainwater-viewer-title');
  const counter = viewer.querySelector('header .eyebrow');
  let current = 0;
  function show(index, scroll = false) {
    current = Math.max(0, Math.min(titles.length - 1, index));
    const number = current + 1;
    const url = '/Thegreentank-deployment-2/climate-technology/rainwater-climate-and-rights/slides/slide-' + number + '.webp';
    const title = titles[current];
    image.src = url;
    image.alt = 'Slide ' + number + ' of 23: ' + title;
    links.forEach(link => link.href = url);
    links[0].setAttribute('aria-label', 'Open slide ' + number + ' full size: ' + title);
    heading.textContent = title;
    counter.textContent = 'Complete presentation · slide ' + number + ' of ' + titles.length;
    buttons.forEach((button, i) => {
      button.classList.toggle('is-current', i === current);
      if (i === current) button.setAttribute('aria-current', 'true');
      else button.removeAttribute('aria-current');
    });
    controls[0].disabled = current === 0;
    controls[1].disabled = current === titles.length - 1;
    if (scroll) viewer.scrollIntoView({behavior: 'smooth', block: 'start'});
  }
  controls[0].addEventListener('click', () => show(current - 1, true));
  controls[1].addEventListener('click', () => show(current + 1, true));
  buttons.forEach((button, i) => button.addEventListener('click', () => show(i, true)));
  window.addEventListener('keydown', event => {
    if (event.key === 'ArrowLeft') show(current - 1);
    if (event.key === 'ArrowRight') show(current + 1);
  });
  show(0);
})();
"""

ARCHIVE_VIEWER_SCRIPT = r"""
(() => {
  const page = document.querySelector('main');
  const toolbar = page?.querySelector('header');
  const heading = toolbar?.querySelector('strong');
  const loading = page?.querySelector('p');
  if (!page || !toolbar || !heading || !loading) return;

  const params = new URLSearchParams(location.search);
  const id = (params.get('id') || '').trim();
  const title = (params.get('title') || 'The Green Tank archive viewer').trim().slice(0, 120);
  const file = (params.get('file') || '').trim();
  loading.remove();
  if (!/^[A-Za-z0-9._-]+$/.test(id) || (file && !/^[A-Za-z0-9._-]+\.pdf$/i.test(file))) {
    const message = document.createElement('section');
    message.style.cssText = 'max-width:740px;margin:auto;padding:50px 24px;line-height:1.7';
    message.innerHTML = '<h1>Choose an Archive item.</h1><p>Use <code>/archive-viewer?id=ARCHIVE_IDENTIFIER</code> to open an item. Add <code>&amp;file=FILENAME.pdf</code> to read a particular PDF.</p>';
    page.append(message);
    return;
  }

  heading.textContent = title;
  const archiveUrl = 'https://archive.org/details/' + encodeURIComponent(id);
  const archiveLink = document.createElement('a');
  archiveLink.href = archiveUrl;
  archiveLink.target = '_blank';
  archiveLink.rel = 'noopener noreferrer';
  archiveLink.textContent = 'Open Archive ↗';
  toolbar.append(archiveLink);

  const reader = document.createElement('iframe');
  reader.src = file
    ? 'https://archive.org/download/' + encodeURIComponent(id) + '/' + encodeURIComponent(file)
    : 'https://archive.org/embed/' + encodeURIComponent(id);
  reader.title = title + ' on Internet Archive';
  reader.allowFullscreen = true;
  reader.style.cssText = 'display:block;flex:1;width:100%;min-height:calc(100vh - 90px);border:0;background:white';
  page.append(reader);
})();
"""

def fetch(url: str, attempts: int = 3) -> bytes:
    parsed = urlparse(url)
    if parsed.netloc == BASE_HOST:
        candidate = SNAPSHOT_ROOT / unquote(parsed.path).lstrip("/")
        if candidate.is_dir():
            candidate = candidate / "index.html"
        if candidate.is_file():
            return candidate.read_bytes()
    if LOCAL_SOURCE_ROOT is not None and parsed.netloc == BASE_HOST:
        candidate = LOCAL_SOURCE_ROOT / unquote(parsed.path).lstrip("/")
        if candidate.is_dir():
            candidate = candidate / "index.html"
        if candidate.is_file():
            return candidate.read_bytes()
        raise FileNotFoundError(f"Missing asset in local development snapshot: {candidate}")
    last = None
    for attempt in range(1, attempts + 1):
        try:
            req = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
            with urlopen(req, timeout=45) as response:
                if response.status >= 400:
                    raise RuntimeError(f"HTTP {response.status}: {url}")
                return response.read()
        except Exception as exc:  # noqa: BLE001
            last = exc
            if attempt < attempts:
                time.sleep(attempt * 2)
    raise RuntimeError(f"Could not fetch {url}: {last}")


def normalize_same_origin(value: str, base_url: str = BASE) -> str | None:
    value = html.unescape(value).strip()
    if not value or value.startswith(("#", "mailto:", "tel:", "javascript:", "data:")):
        return None
    parsed = urlparse(urljoin(base_url, value))
    if parsed.scheme not in {"http", "https"} or parsed.netloc != BASE_HOST:
        return None
    path = parsed.path or "/"
    if parsed.query:
        path += "?" + parsed.query
    return path


def local_path_for_url(path: str) -> Path:
    clean = unquote(path.split("?", 1)[0].split("#", 1)[0]).lstrip("/")
    return OUT / clean


def write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def route_output(route: str) -> Path:
    return OUT / "index.html" if route == "/" else OUT / route.strip("/") / "index.html"


def prefixed_path(path: str) -> str:
    return path if path == PREFIX or path.startswith(PREFIX + "/") else PREFIX + path


def patch_html_paths(text: str) -> str:
    def repl(match: re.Match[str]) -> str:
        value = match.group("url")
        normalized = normalize_same_origin(value)
        if normalized is None:
            return match.group(0)
        fragment = urlparse(urljoin(BASE, html.unescape(value).strip())).fragment
        target = prefixed_path(normalized)
        if target.startswith(PREFIX + "/archive-viewer?"):
            target = target.replace(PREFIX + "/archive-viewer?", PREFIX + "/archive-viewer/?", 1)
        if fragment:
            target += "#" + fragment
        return f'{match.group("attr")}={match.group("q")}{target}{match.group("q")}'
    text = ATTR_URL_RE.sub(repl, text)

    def refresh_tag(match: re.Match[str]) -> str:
        tag = match.group(0)
        if not re.search(r'http-equiv=["\']refresh["\']', tag, re.I):
            return tag

        def refresh_target(content: re.Match[str]) -> str:
            target = normalize_same_origin(content.group("url"))
            if target is None:
                return content.group(0)
            fragment = urlparse(urljoin(BASE, html.unescape(content.group("url")))).fragment
            return (
                content.group("start") + prefixed_path(target)
                + ("#" + fragment if fragment else "") + content.group("q")
            )

        return re.sub(
            r'(?P<start>content=(?P<q>["\'])\s*\d+(?:\.\d+)?;\s*url=)(?P<url>[^"\']+)(?P=q)',
            refresh_target, tag, flags=re.I,
        )

    return re.sub(r'<meta\b[^>]*>', refresh_tag, text, flags=re.I)


def clean_html(text: str) -> str:
    text = SCRIPT_RE.sub("", text)
    text = SCRIPT_PRELOAD_RE.sub("", text)
    text = MODULE_PRELOAD_RE.sub("", text)
    text = text.replace('<meta name="codex-preview" content="development"/>', "")
    text = patch_html_paths(text)
    # Each PDF reader needs its own target when a publication contains two papers.
    if text.count('aria-controls="complete-pdf-document"') > 1:
        controls = iter(range(1, text.count('aria-controls="complete-pdf-document"') + 1))
        targets = iter(range(1, text.count('id="complete-pdf-document"') + 1))
        text = re.sub(r'aria-controls="complete-pdf-document"', lambda _: f'aria-controls="complete-pdf-document-{next(controls)}"', text)
        text = re.sub(r'id="complete-pdf-document"', lambda _: f'id="complete-pdf-document-{next(targets)}"', text)
    return text


def collect_same_origin_urls(text: str) -> set[str]:
    urls = set()
    for match in ATTR_URL_RE.finditer(text):
        normalized = normalize_same_origin(match.group("url"))
        if normalized:
            urls.add(normalized)
    return urls


def patch_css_paths(text: str, css_source_url: str) -> tuple[str, set[str]]:
    nested: set[str] = set()
    def repl(match: re.Match[str]) -> str:
        value = match.group("url")
        normalized = normalize_same_origin(value, base_url=css_source_url)
        if normalized is None:
            return match.group(0)
        nested.add(normalized)
        if value.startswith("/") or value.startswith(BASE):
            q = match.group("q") or ""
            return f"url({q}{prefixed_path(normalized)}{q})"
        return match.group(0)
    return CSS_URL_RE.sub(repl, text), nested


def save_asset(path: str, seen: set[str]) -> None:
    normalized = normalize_same_origin(path)
    if normalized is None or normalized in seen:
        return
    seen.add(normalized)
    source_url = urljoin(BASE, normalized)
    data = fetch(source_url)
    dest = local_path_for_url(normalized)
    expected_digest = APPROVED_PUBLIC_SHA256.get(normalized)
    # Some transport-packed historical indexes reach this client as gzip bytes
    # without a Content-Encoding header. Decode only a mismatching pinned asset;
    # the original backup checksum below must still match before it is saved.
    if (
        expected_digest
        and hashlib.sha256(data).hexdigest() != expected_digest
        and data.startswith(b"\x1f\x8b")
    ):
        data = gzip.decompress(data)
    # The public host can append its request-specific Cloudflare challenge to
    # HTML responses. Remove only that existing transport wrapper, then require
    # the underlying document to match the exact ZIP source checksum.
    if dest.suffix.lower() in {".html", ".htm"}:
        data = CLOUDFLARE_CHALLENGE_RE.sub("", data.decode("utf-8", errors="strict")).encode("utf-8")
    if expected_digest and hashlib.sha256(data).hexdigest() != expected_digest:
        raise RuntimeError(
            f"Source differs from approved full backup: {normalized}; "
            f"bytes={len(data)}, sha256={hashlib.sha256(data).hexdigest()}"
        )
    if dest.suffix.lower() == ".css":
        text = data.decode("utf-8", errors="replace")
        patched, nested = patch_css_paths(text, source_url)
        write_bytes(dest, patched.encode("utf-8"))
        for nested_url in sorted(nested):
            save_asset(nested_url, seen)
    elif dest.suffix.lower() in {".html", ".htm"}:
        text = data.decode("utf-8", errors="replace")
        write_bytes(dest, patch_html_paths(text).encode("utf-8"))
    else:
        write_bytes(dest, data)


def verify_subspace_snapshot() -> None:
    subspace_root = OUT / "ai" / "sub-space"
    latest = json.loads((subspace_root / "latest.json").read_text(encoding="utf-8"))
    manifest = json.loads((subspace_root / "manifest.json").read_text(encoding="utf-8"))
    catalogue = json.loads((subspace_root / "versions.json").read_text(encoding="utf-8"))

    if latest.get("release_id") != SUBSPACE_CURRENT_RELEASE:
        raise RuntimeError(f"Unexpected current Sub Space release: {latest.get('release_id')}")
    if latest.get("publication_state_hash") != SUBSPACE_PUBLICATION_STATE_HASH:
        raise RuntimeError("Current Sub Space publication-state hash changed")

    operational_links = {
        "portal": latest.get("portal"),
        "text_access": latest.get("text_access"),
        "manifest": latest.get("manifest"),
        "modules": latest.get("modules"),
        "versions": latest.get("versions"),
    }
    invalid_links = {
        name: value
        for name, value in operational_links.items()
        if not isinstance(value, str) or not value.startswith(SUBSPACE_ORIGIN)
    }
    if invalid_links:
        raise RuntimeError(f"Sub Space operational links escaped GitHub: {invalid_links}")

    policy = latest.get("reference_policy", {})
    expected_policy = {
        "operational_resolution": "github_deployment_container",
        "operational_origin": SUBSPACE_ORIGIN,
        "public_link_policy": "absolute_github_only",
        "local_copy_role": "inherited_recovery",
        "backup_inheritance": "required",
    }
    policy_errors = {
        key: policy.get(key)
        for key, expected in expected_policy.items()
        if policy.get(key) != expected
    }
    if policy_errors:
        raise RuntimeError(f"Sub Space reference policy changed: {policy_errors}")

    replica_policy = manifest.get("replica_policy", {})
    expected_replica_policy = {
        "public_links": "absolute_github_only",
        "local_copy": "inherited_recovery",
        "backup_inheritance": "required",
        "development_site_links": "prohibited",
        "conversation_node_links": "prohibited",
    }
    replica_errors = {
        key: replica_policy.get(key)
        for key, expected in expected_replica_policy.items()
        if replica_policy.get(key) != expected
    }
    if replica_errors:
        raise RuntimeError(f"Sub Space replica policy changed: {replica_errors}")
    if manifest.get("release_id") != SUBSPACE_CURRENT_RELEASE:
        raise RuntimeError("Stable Sub Space manifest is not the current release")
    if manifest.get("publication_state_hash") != SUBSPACE_PUBLICATION_STATE_HASH:
        raise RuntimeError("Stable Sub Space manifest state hash changed")

    versions = catalogue.get("versions", [])
    release_ids = [entry.get("release_id") for entry in versions]
    if release_ids != SUBSPACE_RELEASES:
        raise RuntimeError(f"Sub Space release inheritance changed: {release_ids}")
    for entry in versions[:-1]:
        if (
            entry.get("status") != "retained"
            or entry.get("routing_status") != "legacy_archival_bytes_preserved"
            or entry.get("embedded_legacy_links") != "non_operational_follow_current_catalogue_routing"
        ):
            raise RuntimeError(f"Retained Sub Space routing metadata changed: {entry}")
    current_entry = versions[-1]
    if current_entry.get("status") != "current" or current_entry.get("routing_status") != "current_github_only":
        raise RuntimeError(f"Current Sub Space routing metadata changed: {current_entry}")

    checksum_targets = SUBSPACE_RELEASE_FILES - {"checksums.sha256"}
    for release in SUBSPACE_RELEASES:
        release_root = subspace_root / "releases" / release
        checksum_lines = (release_root / "checksums.sha256").read_text(encoding="utf-8").splitlines()
        recorded: dict[str, str] = {}
        for line in checksum_lines:
            digest, relative_name = line.split(maxsplit=1)
            recorded[relative_name.strip()] = digest
        if set(recorded) != checksum_targets:
            raise RuntimeError(
                f"Sub Space {release} checksum inventory changed: {sorted(recorded)}"
            )
        for relative_name, expected_digest in recorded.items():
            release_file = release_root / relative_name
            actual_digest = hashlib.sha256(release_file.read_bytes()).hexdigest()
            if actual_digest != expected_digest:
                raise RuntimeError(
                    f"Sub Space {release} checksum mismatch for {relative_name}: {actual_digest}"
                )

    qr_svg = (subspace_root / "portal-qr.svg").read_text(encoding="utf-8")
    if f"<desc>{SUBSPACE_ORIGIN}/</desc>" not in qr_svg:
        raise RuntimeError("Sub Space QR does not encode the GitHub operational container")

    protected_current_files = [
        subspace_root / "latest.json",
        subspace_root / "latest.txt",
        subspace_root / "llms.txt",
        subspace_root / "manifest.json",
        subspace_root / "modules.ndjson",
        subspace_root / "semantic.json",
        subspace_root / "versions.json",
        *(subspace_root / "releases" / SUBSPACE_CURRENT_RELEASE / name for name in SUBSPACE_RELEASE_FILES),
    ]
    prohibited_markers = [
        f"{BASE}/ai/sub-space",
        "sediment://",
        "6f9a1737-d38a-4302-98e0-0496b391fe8e",
    ]
    for protected_file in protected_current_files:
        text = protected_file.read_text(encoding="utf-8", errors="replace")
        matches = [marker for marker in prohibited_markers if marker in text]
        if matches:
            raise RuntimeError(
                f"Protected current Sub Space file contains prohibited target {matches}: {protected_file}"
            )

    print(
        f"Protected {SUBSPACE_CURRENT_RELEASE} GitHub routing and "
        f"{len(SUBSPACE_RELEASES)} inherited releases verified"
    )


def unpack_snapshot(approval: dict, target: Path) -> None:
    parts = []
    for part in approval["snapshot_parts"]:
        data = (Path(__file__).resolve().parent.parent / part["path"]).read_bytes()
        if len(data) != part["bytes"] or hashlib.sha256(data).hexdigest() != part["sha256"]:
            raise RuntimeError(f"Snapshot part checksum mismatch: {part['path']}")
        parts.append(data)
    packed = b"".join(parts)
    if hashlib.sha256(packed).hexdigest() != approval["snapshot_sha256"]:
        raise RuntimeError("Snapshot archive checksum mismatch")
    with tarfile.open(fileobj=io.BytesIO(packed), mode="r:gz") as archive:
        members = archive.getmembers()
        if {m.name for m in members} != set(approval["snapshot_files"]):
            raise RuntimeError("Snapshot file inventory mismatch")
        for member in members:
            if not member.isfile() or member.name.startswith("/") or ".." in Path(member.name).parts:
                raise RuntimeError("Unsafe snapshot entry")
            data = archive.extractfile(member).read()
            if hashlib.sha256(data).hexdigest() != approval["snapshot_files"][member.name]:
                raise RuntimeError(f"Snapshot object checksum mismatch: {member.name}")
            write_bytes(target / member.name, data)


def prepare_snapshot() -> Path:
    target = Path(".mirror-source-v125")
    if target.exists():
        shutil.rmtree(target)
    # Inherit the previously verified archive instead of duplicating unchanged
    # public assets. Both layers are verified before any rendering takes place.
    if PREVIOUS_APPROVED["snapshot_sha256"] != APPROVED["inherited_snapshot_sha256"]:
        raise RuntimeError("Inherited snapshot pin changed")
    unpack_snapshot(PREVIOUS_APPROVED, target)
    unpack_snapshot(APPROVED, target)
    return target


SNAPSHOT_ROOT = prepare_snapshot()


def main() -> int:
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)

    original_pages: dict[str, str] = {}
    discovered_urls: set[str] = set()
    for route in ROUTES:
        # The workflow installs the separately reviewed portable Ghostbusters source.
        if route == "/ghostbusters":
            continue
        text = fetch(urljoin(BASE, route)).decode("utf-8", errors="strict")
        if hashlib.sha256(text.encode("utf-8")).hexdigest() != APPROVED["route_sha256"][route]:
            raise RuntimeError(f"Rendered route differs from approved backup: {route}")
        original_pages[route] = text
        discovered_urls.update(collect_same_origin_urls(text))
        cleaned = clean_html(text)
        if route == "/freedom-vision":
            # The reviewed standalone viewer has no framework hydration dependency.
            # Restore only its exact, checksum-pinned script after stripping runtime scripts.
            cleaned = cleaned.replace("</body>", f'<script src="{PREFIX}/freedom-vision-assets/app.js" defer></script>\n</body>', 1)
        if 'aria-controls="complete-pdf-document' in cleaned or route == "/climate-technology/fame-and-hvo":
            cleaned = cleaned.replace("</body>", f'<script src="{PREFIX}/assets/v124-controls.js" defer></script>\n</body>', 1)
        if route == "/social-technology/monkey-banana":
            mirror_script = f"{PREFIX}/assets/monkey-banana.js"
            cleaned = cleaned.replace("</body>", f'<script src="{mirror_script}" defer></script>\n</body>', 1)
        if route == "/solutions-now/evidence":
            mirror_script = f"{PREFIX}/assets/solutions-evidence.js"
            cleaned = cleaned.replace("</body>", f'<script src="{mirror_script}" defer></script>\n</body>', 1)
        if route == "/finances/the-family-centre":
            mirror_script = f"{PREFIX}/assets/family-centre.js"
            cleaned = cleaned.replace("</body>", f'<script src="{mirror_script}" defer></script>\n</body>', 1)
        if route == "/climate-technology/rainwater-climate-and-rights":
            mirror_script = f"{PREFIX}/assets/rainwater-viewer.js"
            cleaned = cleaned.replace("</body>", f'<script src="{mirror_script}" defer></script>\n</body>', 1)
        if route == "/archive-viewer":
            mirror_script = f"{PREFIX}/assets/archive-viewer.js"
            cleaned = cleaned.replace("</body>", f'<script src="{mirror_script}" defer></script>\n</body>', 1)
        if route.startswith("/solutions-now/settlements") or route == "/climate-change-technology/local-recycling-and-manufacturing":
            mirror_script = f"{PREFIX}/assets/publication-readers.js"
            cleaned = cleaned.replace("</body>", f'<script src="{mirror_script}" defer></script>\n</body>', 1)
        if route in {"/", "/time", "/time/embed"}:
            mirror_script = f"{PREFIX}/assets/time-mirror.js"
            cleaned = cleaned.replace("</body>", f'<script src="{mirror_script}" defer></script>\n</body>', 1)
            if route == "/time":
                cleaned = cleaned.replace(
                    '<section class="time-hero"',
                    '<p class="time-health-note">On this GitHub mirror, live TIME functions call the Green Tank development Site API. The display stops when that service is unavailable.</p><section class="time-hero"',
                    1,
                )
                cleaned = cleaned.replace(f'href="{PREFIX}/v1/', f'href="{BASE}/v1/')
        if route in {"/social-technology/psyonism", "/social-technology/psyonism/machine"}:
            # Keep original JSON bytes; give machines mirror-aware entry URLs separately.
            cleaned = re.sub(
                r'(<link\b(?=[^>]*\brel="alternate")(?=[^>]*\btype="application/json")[^>]*\bhref=")[^"]+("[^>]*>)',
                lambda m: m.group(1) + PREFIX + '/psyonism-mirror.json' + m.group(2), cleaned,
            )
            cleaned = cleaned.replace(
                f'href="{PREFIX}/research/psyon/v1/publication-manifest.json">Read the machine manifest',
                f'href="{PREFIX}/psyonism-mirror.json">Read the machine manifest', 1,
            )
            cleaned = cleaned.replace('P—65 · DEV publication ·', 'P—65 · mirror of DEV version 124 ·')
            cleaned = cleaned.replace(
                'These resources are published on DEV alongside the human edition. The GitHub mirror and its established AI Text Access and AI Sub Space entrances remain unchanged until separate mirror approval.',
                'These resources mirror the approved DEV version 124 publication. AI Text Access and AI Sub Space retain their established GitHub entrances.',
            )
        if route == "/ai":
            cleaned = cleaned.replace(
                'The GitHub mirror and its established AI Sub Space entrances remain unchanged until separate approval.',
                'The mirror now includes the approved Psyonism publication. AI Sub Space retains its established GitHub entrance.',
            )
        write_bytes(route_output(route), cleaned.encode("utf-8"))
        print(f"mirrored route {route}")

    source_record = json.loads(fetch(BASE + '/research/psyon/v1/publication-manifest.json'))
    mirror_origin = SUBSPACE_ORIGIN.removesuffix('/ai/sub-space')
    machine_access = {
        'format': 'green-tank-mirror-publication-access/1',
        'publication_id': 'P—65', 'source_site_version': PREVIOUS_APPROVED['source_site_version'],
        'source_commit': PREVIOUS_APPROVED['source_commit'], 'source_backup_sha256': PREVIOUS_APPROVED['backup_sha256'],
        'human_edition': mirror_origin + '/social-technology/psyonism/',
        'machine_edition': mirror_origin + '/social-technology/psyonism/machine/',
        'ego_human_edition': mirror_origin + '/social-technology/psyonism/#ego-companion',
        'ego_machine_edition': mirror_origin + '/social-technology/psyonism/machine/#ego-adaptive-learning',
        'full_specification': mirror_origin + '/research/psyon/v1/machine/church/Psyon_Religion_V1.json',
        'ego_module': mirror_origin + '/research/psyon/v1/ego/001/machine/Psyon_Ego_Adaptive_Learning_001.json',
        'source_manifest': mirror_origin + '/research/psyon/v1/publication-manifest.json',
        'source_manifest_sha256': APPROVED_PUBLIC_SHA256['/research/psyon/v1/publication-manifest.json'],
        'source_record_policy': 'Original publication records and all supplied files retain their source bytes and DEV provenance. This access record supplies the mirror URLs.',
        'files': [dict(item, href=mirror_origin + urlparse(urljoin(BASE + '/research/psyon/v1/', item['href'])).path) for item in source_record['files']],
    }
    write_bytes(OUT / 'psyonism-mirror.json', (json.dumps(machine_access, indent=2) + '\n').encode())

    for route, markers in {
        '/climate-change-technology/zeolites': ['P—64', '31', 'Zeolites'],
        '/social-technology/psyonism': ['P—65', 'id="ego-companion"', 'Psyon_Ego_Function_Map_001.png', 'Psyon_Ego_Definition_001.pdf', 'Psyon_V1_Complete_Review_Draft.pdf'],
        '/social-technology/psyonism/machine': ['id="ego-adaptive-learning"', 'ego_module.schema.json', 'ego_interaction.schema.json', '06_memory_proposal.json'],
    }.items():
        missing = [marker for marker in markers if marker not in original_pages[route]]
        if missing:
            raise RuntimeError(f'Version 124 publication is incomplete at {route}: {missing}')
    psyon_mirror = route_output('/social-technology/psyonism').read_text()
    reader_targets = re.findall(r'aria-controls="(complete-pdf-document[^"]*)"', psyon_mirror)
    if len(reader_targets) != 2 or len(set(reader_targets)) != 2:
        raise RuntimeError('Psyonism must have two independently addressable PDF readers')
    if len(machine_access['files']) != 85:
        raise RuntimeError('Psyonism source inventory is incomplete')
    print('Version 124 Zeolites, Psyonism, ego companion and mirror machine entrances verified')

    new_publication_markers = {
        '/press': ['id="green-tank-answers"', 'id="answer-001"', 'The Green Tank Answers',
                   'The question as we understood it', 'The Green Tank’s response',
                   'Our question back to James', 'https://www.youtube.com/watch?v=_7ZXIft4jwc',
                   f'href="{PREFIX}/library#publication-66"',
                   f'href="{PREFIX}/research/Who_Collects_the_Rent_Now.pdf"'],
        '/library': ['id="publication-66"', 'P—66', 'Release 60', '66 publications',
                     '285 public research files', f'href="{PREFIX}/press#answer-001"',
                     f'href="{PREFIX}/research/Who_Collects_the_Rent_Now.pdf"'],
    }
    for route, markers in new_publication_markers.items():
        page = route_output(route).read_text(encoding="utf-8")
        missing = [marker for marker in markers if marker not in page]
        if missing:
            raise RuntimeError(f"Answers 001 is incomplete at {route}: {missing}")
    print("DEV 125 Answers 001 Press Room, source-video link, Library P—66 and PDF cross-links verified")

    write_bytes(OUT / "assets" / "monkey-banana.js", MONKEY_BANANA_SCRIPT.encode("utf-8"))
    write_bytes(OUT / "assets" / "solutions-evidence.js", SOLUTIONS_EVIDENCE_SCRIPT.encode("utf-8"))
    write_bytes(OUT / "assets" / "family-centre.js", FAMILY_CENTRE_SCRIPT.encode("utf-8"))
    write_bytes(OUT / "assets" / "rainwater-viewer.js", RAINWATER_SCRIPT.encode("utf-8"))
    write_bytes(OUT / "assets" / "archive-viewer.js", ARCHIVE_VIEWER_SCRIPT.encode("utf-8"))
    write_bytes(OUT / "assets" / "time-mirror.js", Path(__file__).with_name("time-mirror.js").read_bytes())
    write_bytes(OUT / "assets" / "publication-readers.js", Path(__file__).with_name("publication-readers.js").read_bytes())
    write_bytes(OUT / "assets" / "v106-controls.js", Path(__file__).with_name("v106-controls.js").read_bytes())
    write_bytes(OUT / "assets" / "v124-controls.js", Path(__file__).with_name("v124-controls.js").read_bytes())
    reader_data = Path(__file__).with_name("settlement-reader-data.json").read_bytes()
    if hashlib.sha256(reader_data).hexdigest() != APPROVED["settlement_reader_data_sha256"]:
        raise RuntimeError("Settlement reader data differs from approved backup")
    stories = json.loads(reader_data)
    if [book["number"] for book in stories] != [1, 2, 3, 4] or sum(len(book["readerPages"]) for book in stories) != 52:
        raise RuntimeError("The complete four-part, 52-page story sequence is required")
    write_bytes(OUT / "assets" / "settlement-reader-data.json", reader_data)

    freedom = original_pages["/freedom-vision"]
    if 'href="/freedom-vision"' not in original_pages["/"]:
        raise RuntimeError("Freedom Vision homepage tab missing")
    for marker in ['id="documents-books"', 'id="reader-search-form"', 'id="reader-results-list"']:
        if marker not in freedom:
            raise RuntimeError(f"Freedom Vision control missing: {marker}")
    if 'id="tts-' in freedom or 'Read Aloud' in freedom:
        raise RuntimeError("Deferred local narration returned unexpectedly")
    live_world = re.search(r'<section id="live-world"[\s\S]*?</section>', freedom)
    if not live_world:
        raise RuntimeError("Approved Live World section missing")
    camera_links = re.findall(r'<a\b[^>]*>', live_world.group())
    for destination in ["https://www.earthcam.com/", "https://opencctv.org/cameras/live-cameras"]:
        matching = [link for link in camera_links if f'href="{destination}"' in link]
        if len(matching) != 1 or 'target="_blank"' not in matching[0] or 'rel="noopener noreferrer"' not in matching[0]:
            raise RuntimeError(f"Approved external camera link changed: {destination}")
    if re.search(r'<(?:img|video|audio|iframe|script)\b', live_world.group(), re.I):
        raise RuntimeError("Live World must retain source links without embedded camera media")
    if 'Linux' not in original_pages["/linux"]:
        raise RuntimeError("Linux page missing")

    home = original_pages["/"]
    library = original_pages["/library"]
    ai = original_pages["/ai"]
    subspace = original_pages["/ai/sub-space"]
    text_access = original_pages["/ai/sub-space/text-access"]
    for route, page in {
        "/": home,
        "/ai": ai,
        "/ai/sub-space": subspace,
        "/ai/sub-space/text-access": text_access,
    }.items():
        misdirected = []
        for match in ATTR_URL_RE.finditer(page):
            value = html.unescape(match.group("url")).strip()
            target = urlparse(urljoin(BASE, value))
            if target.netloc == BASE_HOST and target.path.startswith("/ai/sub-space"):
                misdirected.append(value)
        if misdirected:
            raise RuntimeError(
                f"{route} contains development-site Sub Space targets: {sorted(set(misdirected))}"
            )

    required_home = [
        "Before we judge",
        "Sixty-five publications",
        "P—29",
        "P—30",
        "P—31",
        "P—32",
        "P—33",
        "P—34",
        "P—35",
        "P—36",
        "P—37",
        "P—38",
        "P—39",
        "P—40",
        "P—41",
        "P—42",
        "P—43",
        "P—44",
        "P—45",
        "P—46",
        "P—47",
        "P—48",
        "P—49",
        "P—50",
        "P—51",
        "P—52",
        "P—53",
        "P—54",
        "P—55",
        "P—56",
        "Population, Permission and Sustainability",
        "/solutions-now/settlements",
        "https://www.facebook.com/profile.php?id=61595354184053",
        "The Ego as Predictive Imagination",
        "Emotioning",
        "A Call for Legalisation of Cannabis Through the NHS",
        "home-utc-clock",
        "/time",
        "PRE-ENABLER",
        "/social-technology/pre-enabler",
        "Law and Policy in Medicine",
        "/social-technology/health-systems-and-patient-choice/law-and-policy-in-medicine",
        "Climate Technology",
        "Climate Change Technology",
        "Culture",
        "/culture",
        "/climate-change-technology",
        "/climate-technology/rainwater-climate-and-rights",
        "Where Have All the Houses Gone?",
        "/social-technology/justice-and-accountability/where-have-all-the-houses-gone",
        "PACE — Public Assistance, Communication and Emergency Support",
        "/social-technology/public-service-and-community-resilience/pace",
        "Where Do We Expect God to Live?",
        "/social-technology/where-do-we-expect-god-to-live",
        "NHS Interim Needs and Adjustments Certificate",
        "/social-technology/health-systems-and-patient-choice/interim-needs-and-adjustments-certificate",
        "Public Duty and Democratic Accountability",
        "/social-technology/public-duty-and-democratic-accountability",
        "The Family Centre",
        "/finances/the-family-centre",
        "The Democratic Centre as a Shared Civic Space",
        "/social-technology/democratic-centre",
        "CL17 — Emission Transitive Emission",
        "Friendship Three",
        "The Friendship Treaty",
        "Solutions Now",
        "Freedom to Live",
        "When Organisations Fail",
        "Drugs &amp; Society",
        "NHS Right to Choose",
        "Finances",
        "Universal Payment and Shared Growth",
        "Psy-chology",
        "Loss Is Not Nothing",
        "Learning Is a Matter of Perspective",
        "Monkey Banana",
        "OCD to CURL",
        "Simulators",
        "Fashion Police",
        "/fashion-police",
        "https://ministryofducks.github.io/",
        ">MOD<",
        "AI Sub Space",
        "GitHub read-only container",
        f"{SUBSPACE_ORIGIN}",
        "AI Text Access",
        f"{SUBSPACE_ORIGIN}/text-access/",
    ]
    missing_home = [m for m in required_home if m not in home]
    if missing_home:
        raise RuntimeError(f"Dev homepage lost expected v87 structure: {missing_home}")

    required_ai = [
        "AI",
        "AI Sub Space",
        "Intelligence should have somewhere safe to",
        "passive, read-only publication",
        "Objects are offered.",
        "Visitors remain free.",
        "No comments, prompts, uploads or write surface.",
        SUBSPACE_ORIGIN,
    ]
    missing_ai = [m for m in required_ai if m not in ai]
    if missing_ai:
        raise RuntimeError(f"Dev AI doorway lost expected v87 structure: {missing_ai}")

    required_subspace = [
        "AI Sub Space · D-DSK",
        "A quiet place for intelligence to",
        "Read only",
        "No write surface",
        "Direct machine access",
        "Begin with the smallest object",
        "AI Text Access",
        "Open AI Text Access",
        f"{SUBSPACE_ORIGIN}/text-access/",
        f"{SUBSPACE_ORIGIN}/latest.txt",
        f"{SUBSPACE_ORIGIN}/latest.json",
        f"{SUBSPACE_ORIGIN}/versions.json",
        "Operational access is anchored to GitHub.",
        "inherited local Sub Space recovery data",
        "AI_Sub_Space_D_DSK_Design_and_Publishing_Instructions.pdf",
        "The container supplies objects. The observer supplies processing.",
    ]
    missing_subspace = [m for m in required_subspace if m not in subspace]
    if missing_subspace:
        raise RuntimeError(
            f"Dev AI Sub Space lost expected v87 structure: {missing_subspace}"
        )

    required_text_access = [
        "AI Sub Space · compatibility entrance",
        "AI Text Access",
        "If you can read this sentence, the HTML compatibility entrance is working.",
        "Essential release record",
        SUBSPACE_CURRENT_RELEASE,
        SUBSPACE_PUBLICATION_STATE_HASH,
        "Read-only publication",
        "External only",
        "GitHub operational container",
        "Inherited recovery",
        "One publication, several readable forms",
        f"{SUBSPACE_ORIGIN}/latest.txt",
        f"{SUBSPACE_ORIGIN}/llms.txt",
        f"{SUBSPACE_ORIGIN}/latest.json",
        f"{SUBSPACE_ORIGIN}/manifest.json",
        f"{SUBSPACE_ORIGIN}/modules.ndjson",
        f"{SUBSPACE_ORIGIN}/versions.json",
        "resolve only to the GitHub Sub Space container",
        "inherited local recovery copy",
        "It accepts no prompts, uploads, visitor code or returned results.",
        "Two entrances. One read-only publication.",
    ]
    missing_text_access = [m for m in required_text_access if m not in text_access]
    if missing_text_access:
        raise RuntimeError(
            f"Dev AI Text Access lost expected v87 structure: {missing_text_access}"
        )

    expected_project_destinations = [
        "/solutions-now",
        "/library#publication-02",
        "/library#publication-02",
        "/library#publication-02",
        "/solutions-now",
        "/library#publication-01",
        "/phantom-concorde",
        "/library#publication-10",
        "/climate-technology/emission-transitive-emission",
    ]
    actual_project_destinations = re.findall(
        r'<a\s+class=["\']project-open["\']\s+href=["\']([^"\']+)["\']',
        home,
        re.I,
    )
    if actual_project_destinations != expected_project_destinations:
        raise RuntimeError(
            "Homepage project destinations changed: "
            f"expected={expected_project_destinations}, actual={actual_project_destinations}"
        )
    if home.count(">Open subject<") != 9:
        raise RuntimeError("Homepage must retain exactly nine Open subject links")

    expected_mirror_project_destinations = [prefixed_path(path) for path in expected_project_destinations]
    mirrored_home = (OUT / "index.html").read_text(encoding="utf-8")
    actual_mirror_project_destinations = re.findall(
        r'<a\s+class=["\']project-open["\']\s+href=["\']([^"\']+)["\']',
        mirrored_home,
        re.I,
    )
    if actual_mirror_project_destinations != expected_mirror_project_destinations:
        raise RuntimeError(
            "Mirrored homepage project destinations changed: "
            f"expected={expected_mirror_project_destinations}, "
            f"actual={actual_mirror_project_destinations}"
        )

    required_library = [
        f"Release {SOURCE_RELEASE}",
        f"{SOURCE_PUBLICATION_COUNT} publications",
        f"{sum(path.startswith('/research/') for path in APPROVED_PUBLIC_SHA256)} public research files",
        "P—29",
        "P—30",
        "P—31",
        "P—32",
        "P—33",
        "P—34",
        "P—35",
        "P—36",
        "P—37",
        "P—38",
        "P—39",
        "P—40",
        "P—41",
        "P—42",
        "P—43",
        "P—44",
        "P—45",
        "P—46",
        "P—47",
        "P—48",
        "P—49",
        "P—50",
        "P—51",
        "P—52",
        "P—53",
        "The Ego as Predictive Imagination",
        "Emotioning",
        "Emotioning_OED_Evidence_Submission_2026-09-20.pdf",
        "Ego_Simple_Universal_Model_2026-09-30.pdf",
        "Ego_Predictive_Imagination_Detailed_Model_2026-09-30.pdf",
        "A Call for Legalisation of Cannabis Through the NHS",
        "A_Call_for_Legalisation_of_Cannabis_Through_the_NHS_Supplement_Appendices_A-C_2026-09-29.pdf",
        "PRE-ENABLER",
        "/social-technology/pre-enabler",
        "Law and Policy in Medicine",
        "/social-technology/health-systems-and-patient-choice/law-and-policy-in-medicine",
        "Law_and_Policy_in_Medicine_Evidence_Paper_v1.pdf",
        "PRE_ENABLER_Form_Pack_PE1_v1_0.pdf",
        "Green_Tank_Rainwater_Climate_and_Rights_2026-09-23.pptx",
        "Where Have All the Houses Gone?",
        "/social-technology/justice-and-accountability/where-have-all-the-houses-gone",
        "Section_106_Coordinated_Cross_Agency_Covering_Letter_2026-09-22.pdf",
        "Section_106_Cross_Agency_Combined_Investigation_2026-09-22.pdf",
        "PACE — Public Assistance, Communication and Emergency Support",
        "/social-technology/public-service-and-community-resilience/pace",
        "National_PACE_Resilience_Service_Proposal.pdf",
        "National_PACE_Resilience_Service_Proposal.docx",
        "Where Do We Expect God to Live?",
        "/social-technology/where-do-we-expect-god-to-live",
        "NHS Interim Needs and Adjustments Certificate",
        "/social-technology/health-systems-and-patient-choice/interim-needs-and-adjustments-certificate",
        "Public Duty and Democratic Accountability",
        "/social-technology/public-duty-and-democratic-accountability",
        "The Family Centre: A Possible Future for Living Civic Support",
        "/finances/the-family-centre",
        "The Democratic Centre as a Shared Civic Space",
        "Open the Democratic Centre paper",
        "CL17 — Emission Transitive Emission",
        "Solutions Now",
        "Freedom to Live",
        "Justice &amp; Accountability",
        "When Organisations Fail",
        "Drugs &amp; Society",
        "Health systems · NHS continuity",
        "NHS Right to Choose",
        "Finances",
        "Universal Payment and Shared Growth",
        "Psy-chology",
        "Loss Is Not Nothing",
        "Learning Is a Matter of Perspective",
        "Monkey Banana",
        "OCD to CURL",
        "Voting Without Fear",
        "Friendship Two - From Ducks to Humans",
        "Friendship Three",
        "The Friendship Treaty",
    ]
    missing_library = [m for m in required_library if m not in library]
    if missing_library:
        raise RuntimeError(f"Dev library lost expected v87 structure: {missing_library}")

    houses = original_pages[
        "/social-technology/justice-and-accountability/where-have-all-the-houses-gone"
    ]
    required_houses = [
        "P—47",
        "Where Have All",
        "the Houses Gone?",
        "Section 106 Affordable Housing: A Request for Reconciliation and Coordinated Investigation",
        "Reconciliation gap ≠ missing home ≠ wrongdoing",
        "946",
        "21,879",
        "53",
        "A statistical gap is not a criminal allegation.",
        "Section_106_Coordinated_Cross_Agency_Covering_Letter_2026-09-22.pdf",
        "Section_106_Cross_Agency_Combined_Investigation_2026-09-22.pdf",
        "f94148f8adb79b215b54a2b4369070d6d8efafe775a0e779a37e9d8dd7976104",
        "304a653f6ede7382675fbdcfeebfd443c0928758e8b6c93ee71683a1eb238bc4",
    ]
    missing_houses = [marker for marker in required_houses if marker not in houses]
    if missing_houses:
        raise RuntimeError(f"P—47 housing publication verification failed: {missing_houses}")

    pace = original_pages[
        "/social-technology/public-service-and-community-resilience/pace"
    ]
    required_pace = [
        "Public Service &amp; Community Resilience · P—46",
        "Public Assistance, Communication and Emergency Support",
        "Not a current public service",
        "cannot stop, search, detain, pursue, penalise or compel anyone",
        "Help is available because a person needs it",
        "three years of licensed driving experience",
        "genuine living wage",
        "A ceiling is not a target",
        "govern PACE fleet vehicles only",
        "not an unaccountable surveillance fleet",
        "Begin parked",
        "PACE has the practical means to help but no general power to control people",
        "Illustrative concept image",
        "Not a final vehicle specification",
        "National_PACE_Resilience_Service_Proposal.pdf",
        "National_PACE_Resilience_Service_Proposal.docx",
        "pace-community-vehicle-concept.png",
    ]
    missing_pace = [marker for marker in required_pace if marker not in pace]
    if missing_pace:
        raise RuntimeError(f"P—46 PACE verification failed: {missing_pace}")

    moral_mirror = original_pages["/social-technology/where-do-we-expect-god-to-live"]
    required_moral_mirror = [
        "P—45",
        "Where do we expect",
        "God to live?",
        "If every person bears God’s image",
        "Human beings do not literally force God to live there",
        "When you condemn another person to misery",
        "whom are you truly punishing?",
        "Love does not merely visit suffering; it works to end it.",
        "Those who understand the sacred differently",
        "This is not an invitation to admire suffering or call it sacred.",
        "/social-technology/friendship-three",
        "/social-technology/care-for-those-who-care-for-us",
        "/solutions-now",
        "/social-technology/justice-and-accountability",
    ]
    missing_moral_mirror = [m for m in required_moral_mirror if m not in moral_mirror]
    if missing_moral_mirror:
        raise RuntimeError(f"P—45 moral-mirror verification failed: {missing_moral_mirror}")

    finances = original_pages["/finances"]
    required_finances = [
        "What income security",
        "could make possible.",
        "Possible lived result · P—42",
        "Enter the Family Centre",
        "/finances/the-family-centre",
    ]
    missing_finances = [m for m in required_finances if m not in finances]
    if missing_finances:
        raise RuntimeError(f"Finances collection verification failed: {missing_finances}")

    family_centre = original_pages["/finances/the-family-centre"]
    required_family_centre = [
        "P—42",
        "The Family Centre",
        "A place built for living.",
        "Possible future, not promised outcome",
        "Three parts of one possibility",
        "View the presentation here",
        "Transformation without abandonment",
        "Care without paternalism",
        "Complete presentation · 18 slides",
        "The change is deeper than a new sign",
        "Selected evidence and policy context",
        "The_Family_Centre_Before_Now_After_September_2026.pptx",
        "aa686d8ec321648aa90771eb3a9f40c5973d61e045725dbc4b8198586db482b3",
    ]
    missing_family_centre = [m for m in required_family_centre if m not in family_centre]
    if missing_family_centre:
        raise RuntimeError(f"Family Centre publication verification failed: {missing_family_centre}")
    family_slide_buttons = re.findall(
        r'<li><button\s+type=["\']button["\']',
        family_centre,
        re.I,
    )
    if len(family_slide_buttons) != 18:
        raise RuntimeError(
            f"Family Centre viewer must retain exactly 18 slide controls; found {len(family_slide_buttons)}"
        )

    fashion_police = original_pages["/fashion-police"]
    required_fashion_police = [
        "The Fashion",
        "Police Are",
        "Hear.",
        "The one law",
        "The Fashion Police shall have no authority over fashion.",
        "You can wear that.",
        "Weird is not a crime.",
        "Clothing is not consent.",
        "Investigate harm.",
        "Never prosecute taste.",
        "David Bowie:",
        "spirit of the Commissioner.",
        "CASE FILE 1982 · VALLEY GIRL",
        "Trying to quit fashion is also fashion.",
        "I will not arrest difference.",
        "I will investigate harm.",
        "I will tell nobody.",
        "I will tell everybody.",
        "F-z6u5hFgPk",
        "R5Q1yVLSR3I",
        "bIOocUQkfzk",
        "www.davidbowie.com",
        "www.zappa.com",
        "An unofficial cultural tribute and interpretation.",
        "It does not claim endorsement by David Bowie’s estate or representatives.",
        'id="wanted"',
        "Hug boss energy.",
        "/fashion-police/devon-retro-fashion-wanted.webp",
        "/fashion-police/devonshire-fashion-comeback.webp",
        "/fashion-police/tigger-family-wellies-sighting.webp",
        "/fashion-police/wheely-shoes-wanted.webp",
        "/fashion-police/light-up-disco-wanted.webp",
    ]
    missing_fashion_police = [m for m in required_fashion_police if m not in fashion_police]
    if missing_fashion_police:
        raise RuntimeError(f"Fashion Police verification failed: {missing_fashion_police}")

    culture = original_pages["/culture"]
    required_culture = [
        "leaves clues.",
        "Pasty Quest",
        "/pasty-quest",
        "hug boss energy",
        "/fashion-police#wanted",
        "/music",
    ]
    missing_culture = [marker for marker in required_culture if marker not in culture]
    if missing_culture:
        raise RuntimeError(f"Culture collection verification failed: {missing_culture}")

    pasty_quest = original_pages["/pasty-quest"]
    required_pasty_quest = [
        "Who rolled the first pasty",
        "The Source of Pasty Truth Challenge",
        "/archive-viewer?id=source-of-pasty-truth-challenge",
        "Source_of_Pasty_Truth_Challenge.pdf",
        "Source_of_Pasty_Truth_Challenge.pptx",
        "Source_of_Pasty_Truth_Challenge_Report.pdf",
        "Source_of_Pasty_Truth_Challenge_Report.docx",
        "Can you find more proof?",
        "Pasty%20Quest%20evidence",
    ]
    missing_pasty_quest = [marker for marker in required_pasty_quest if marker not in pasty_quest]
    if missing_pasty_quest:
        raise RuntimeError(f"Pasty Quest verification failed: {missing_pasty_quest}")

    viewer = original_pages["/archive-viewer"]
    if "The Green Tank archive viewer" not in viewer or "Opening reader" not in viewer:
        raise RuntimeError("Reusable Archive viewer source is incomplete")
    mirrored_viewer = route_output("/archive-viewer").read_text(encoding="utf-8")
    if f"{PREFIX}/assets/archive-viewer.js" not in mirrored_viewer:
        raise RuntimeError("Reusable Archive viewer script was not installed")
    mirrored_pasty = route_output("/pasty-quest").read_text(encoding="utf-8")
    if f"{PREFIX}/archive-viewer/?id=source-of-pasty-truth-challenge" not in mirrored_pasty:
        raise RuntimeError("Pasty Quest viewer path is not valid for GitHub Pages")

    music = original_pages["/music"]
    required_music = [
        "Hear the influence. Keep the choice.",
        "Mini Knots – Let Me Untie You Tuo",
        "/music/knots-untying-through-perspective",
        "/music/knots-1",
        "CC0 — No Rights Reserved",
        "Internet Archive players",
        "Eight unique players from the Knots archive",
        "Red Hot Voodoo — Let Me Untie You",
        "knots-red-hot-voodoo-let-me-untie-you",
        "/music/red-hot-voodoo-let-me-untie-you.webp",
        "SoundCloud and Internet Archive",
    ]
    missing_music = [m for m in required_music if m not in music]
    if missing_music:
        raise RuntimeError(f"Dev Music page lost expected version 87 structure: {missing_music}")

    expected_archive_player_ids = [
        "the-green-tank-knots-let-me-untie-you-complete-video-collection-2026?playlist=1&list_height=240",
        "knots-let-me-untie-you-3",
        "knots-Universal-Let-me-untie-you",
        "knots-pop-say-hello-a",
        "knots-commercial-Let-me-untie-you",
        "knots-let-me-auntie-uoo-say-hello",
        "knots-Let-me-untie-you",
        "Knots-POP-Let-me-untie-you",
        "knots-red-hot-voodoo-let-me-untie-you",
    ]
    actual_archive_player_ids = [html.unescape(value) for value in re.findall(
        r'src=["\']https://archive\.org/embed/([^"\']+)["\']',
        music,
        re.I,
    )]
    if actual_archive_player_ids != expected_archive_player_ids:
        raise RuntimeError(
            "Music archive player set changed: "
            f"expected={expected_archive_player_ids}, actual={actual_archive_player_ids}"
        )
    if actual_archive_player_ids.count("knots-commercial-Let-me-untie-you") != 1:
        raise RuntimeError("Commercial Music archive player must appear exactly once")
    playlist = re.search(r'<iframe\b[^>]*src=["\']https://archive\.org/embed/the-green-tank-knots-let-me-untie-you-complete-video-collection-2026[^>]*>', music)
    if not playlist or re.search(r'autoplay', html.unescape(playlist.group()), re.I):
        raise RuntimeError("Approved Music playlist must remain present without autoplay")
    if music.index(playlist.group()) > music.index("https://soundcloud.com/thegreentank"):
        raise RuntimeError("Approved Archive playlist must remain above the existing Music channels")

    journey = original_pages["/music/knots-untying-through-perspective"]
    required_journey = [
        "Untying Through Perspective",
        "Mini Knots – Let Me Untie You Tuo",
        "dynamic children’s book",
        "60 recordings",
        "CC0 — No Rights Reserved",
        "knots-Let-me-untie-you",
        "knots-let-me-auntie-uoo-say-hello",
        "knots-let-me-untie-you-3",
        "knots-pop-say-hello-a",
        "knots-commercial-Let-me-untie-you",
        "knots-Universal-Let-me-untie-you",
    ]
    missing_journey = [m for m in required_journey if m not in journey]
    if missing_journey:
        raise RuntimeError(f"Knots chronology verification failed: {missing_journey}")

    protocol = original_pages["/music/knots-1"]
    required_protocol = [
        "KNOTS/1.0",
        "prompt-injection resistance",
        "not</strong> a complete technical security solution",
        "Emotion and feeling are not stripped away",
        "automatic_response != verified_truth",
        "input → internal state → test → decision → action → feedback",
    ]
    missing_protocol = [m for m in required_protocol if m not in protocol]
    if missing_protocol:
        raise RuntimeError(f"KNOTS/1.0 verification failed: {missing_protocol}")

    social = original_pages["/social-technology"]
    required_social = [
        "Technology is also",
        "Safeguarding · evidence · prevention · P—50",
        "PRE-ENABLER",
        "/social-technology/pre-enabler",
        "Public Service &amp; Community Resilience · new proposal · P—46",
        "PACE — Public Assistance, Communication and Emergency Support",
        "/social-technology/public-service-and-community-resilience/pace",
        "The common table.",
        "Not the halfway opinion.",
        "Democratic Centre",
        "/social-technology/democratic-centre",
        "Drugs:",
        "Evidence, Experience &amp; Supply.",
        "Health Systems",
        "Patient choice should include the right to remain in continuous NHS care",
        "NHS Interim Needs and Adjustments Certificate",
        "open provider study",
        "/social-technology/drugs-and-society",
        "/social-technology/health-systems-and-patient-choice",
        "Justice &amp; Accountability",
        "/social-technology/justice-and-accountability",
        "Friendship · three public letters",
        "/social-technology/friendship-three",
        "Friendship Three",
        "/finances/the-family-centre",
        "The Family Centre",
        "Public Duty and Democratic Accountability",
        "/social-technology/public-duty-and-democratic-accountability",
    ]
    missing_social = [m for m in required_social if m not in social]
    if missing_social:
        raise RuntimeError(f"Social Technology verification failed: {missing_social}")

    democratic_centre = original_pages["/social-technology/democratic-centre"]
    required_democratic_centre = [
        "P—41",
        "The Democratic Centre",
        "as a Shared Civic Space.",
        "A place, not a halfway political opinion",
        "Separate the views.",
        "Keep the people together.",
        "Existing perspective · P—18",
        "Existing perspective · P—24",
        "false equivalence",
        "A proposal to test,",
        "not a centre to obey.",
        "46 references",
        "supplied DOCX is preserved unchanged",
        "Alex_Anderson_The_Democratic_Centre_As_A_Shared_Civic_Space.pdf",
        "Alex_Anderson_The_Democratic_Centre_As_A_Shared_Civic_Space.docx",
    ]
    missing_democratic_centre = [
        marker for marker in required_democratic_centre if marker not in democratic_centre
    ]
    if missing_democratic_centre:
        raise RuntimeError(
            f"Democratic Centre verification failed: {missing_democratic_centre}"
        )

    public_duty = original_pages[
        "/social-technology/public-duty-and-democratic-accountability"
    ]
    required_public_duty = [
        "P—43",
        "Public Duty and",
        "Democratic Accountability.",
        "Political disagreement remains protected. Public office remains accountable.",
        "Operational policy reference",
        "A trigger is not guilt",
        "Protected circumstances",
        "Political independence",
        "Electors decide",
        "Public Service Ledger",
        "A dated operating reference—not finished law.",
        "Not legal advice",
        "no allegation against a named MP",
        "MP_Public_Duty_Second_Jobs_Transparency_and_Recall_Operational_Reference.pdf",
        "MP_Public_Duty_Second_Jobs_Transparency_and_Recall_Operational_Reference.docx",
    ]
    missing_public_duty = [m for m in required_public_duty if m not in public_duty]
    if missing_public_duty:
        raise RuntimeError(
            f"Public Duty and Democratic Accountability verification failed: {missing_public_duty}"
        )

    friendship_three = original_pages["/social-technology/friendship-three"]
    required_friendship_three = [
        "P—39",
        "Friendship Three",
        "The Friendship",
        "Treaty",
        "We Would Like to Live Too, Please",
        "Dear Victoria",
        "My name is AL",
        "This land is held for life",
        "OVERWHELMED",
        "I cannot safely process this interaction",
        "This is not a threat or a wish for anyone",
        "Being wrong is not defeat",
        "Let friendship cross every border that domination and fear have built",
    ]
    missing_friendship_three = [m for m in required_friendship_three if m not in friendship_three]
    if missing_friendship_three:
        raise RuntimeError(f"Friendship Three verification failed: {missing_friendship_three}")

    drugs = original_pages["/social-technology/drugs-and-society"]
    required_drugs = [
        "Four kinds of knowledge.",
        "Drug Knowledge, Body Autonomy and Patient Choice",
        "How fentanyl is making its way to UK streets",
        "Investigation announced · findings not yet published",
        "What happens to NHS Right to Choose funding after referral?",
        "/social-technology/drugs-and-society/drug-knowledge-body-autonomy-and-patient-choice",
        "/social-technology/health-systems-and-patient-choice",
    ]
    missing_drugs = [m for m in required_drugs if m not in drugs]
    if missing_drugs:
        raise RuntimeError(f"Drugs & Society verification failed: {missing_drugs}")

    drug_paper = original_pages[
        "/social-technology/drugs-and-society/drug-knowledge-body-autonomy-and-patient-choice"
    ]
    required_drug_paper = [
        "P—36 · discussion draft",
        "From punishment to care",
        "A signal is not proof.",
        "Transformation,",
        "not abolition.",
        "Drug_Knowledge_Body_Autonomy_and_Patient_Choice.pdf",
        "Drug_Knowledge_Body_Autonomy_and_Patient_Choice.docx",
    ]
    missing_drug_paper = [m for m in required_drug_paper if m not in drug_paper]
    if missing_drug_paper:
        raise RuntimeError(f"Drug paper verification failed: {missing_drug_paper}")

    health_study = original_pages["/social-technology/health-systems-and-patient-choice"]
    required_health_study = [
        "Choice should include",
        "staying with the NHS.",
        "Three distinct pieces of work",
        "Law and Policy in Medicine",
        "/social-technology/health-systems-and-patient-choice/law-and-policy-in-medicine",
        "Related across agencies · P—50",
        "/social-technology/pre-enabler",
        "New policy proposal · P—44",
        "Read the complete publication frame",
        "A right to choose",
        "long-term NHS care.",
        "/social-technology/health-systems-and-patient-choice/interim-needs-and-adjustments-certificate",
        "Open question · source document",
        "Follow public money through",
        "private provision.",
        "Five links must remain connected.",
        "A suspicion is not a finding.",
        "NHS Right to Choose Data Acquisition Survey",
        "NHS_Right_to_Choose_Data_Acquisition_Survey.docx",
        "does not establish financial loss, fraud, unlawful billing",
    ]
    missing_health_study = [m for m in required_health_study if m not in health_study]
    if missing_health_study:
        raise RuntimeError(f"Health Systems study verification failed: {missing_health_study}")

    medicine = original_pages[
        "/social-technology/health-systems-and-patient-choice/law-and-policy-in-medicine"
    ]
    required_medicine = [
        "P—49", "Law and Policy", "in Medicine.", "Research and decision support",
        "not individual legal advice", "17-page evidence paper", "four practical tools",
        "Law_and_Policy_in_Medicine_Introduction_2026-09-27.txt",
        "Law_and_Policy_in_Medicine_Evidence_Paper_v1.pdf",
        "Doctor_Legal_Abilities_and_Duties_v1.pdf",
        "Patient_Legal_Standing_Against_NHS_Policy_v1.pdf",
        "NHS_Policy_vs_Law_Assessment_v1.pdf",
        "GP_Obstruction_Treatment_Access_and_Medication_Safety_v1.pdf",
    ]
    missing_medicine = [marker for marker in required_medicine if marker not in medicine]
    if missing_medicine:
        raise RuntimeError(f"Law and Policy in Medicine verification failed: {missing_medicine}")

    pre_enabler = original_pages["/social-technology/pre-enabler"]
    required_pre_enabler = [
        "P—50", "PRE-", "ENABLER.", "persistent case reference",
        "evidence that may clear", "not an operating public registry",
        "does not register a case", "personal testimony",
        "have not been independently verified", "blank PE-1",
        "PRE_ENABLER_Interagency_Architecture_Introduction_v1_0.pdf",
        "PRE_ENABLER_Following_Introduction_Context_2026-09-27.txt",
        "PRE_ENABLER_Concept_Paper_v3_0.pdf",
        "PRE_ENABLER_Form_Pack_PE1_v1_0.pdf",
    ]
    missing_pre_enabler = [marker for marker in required_pre_enabler if marker not in pre_enabler]
    if missing_pre_enabler:
        raise RuntimeError(f"PRE-ENABLER verification failed: {missing_pre_enabler}")

    interim_certificate = original_pages[
        "/social-technology/health-systems-and-patient-choice/interim-needs-and-adjustments-certificate"
    ]
    required_interim_certificate = [
        "P—44",
        "NHS Interim Needs and Adjustments Certificate",
        "The right to remain in NHS care",
        "Proposed statutory certificate",
        "not yet enacted",
        "NHS continuity choice",
        "Good-faith clinical judgment",
        "No loss of existing rights",
        "NHS_Interim_Needs_and_Adjustments_Certificate_Policy_Proposal_2026.docx",
    ]
    missing_interim_certificate = [
        marker for marker in required_interim_certificate if marker not in interim_certificate
    ]
    if missing_interim_certificate:
        raise RuntimeError(
            f"Interim Needs and Adjustments Certificate verification failed: {missing_interim_certificate}"
        )

    justice = original_pages["/social-technology/justice-and-accountability"]
    required_justice = [
        "P—37",
        "When Organisations",
        "Corporate Manslaughter and Preventable Death in the United Kingdom",
        "not legal advice",
        "no finding of guilt",
        "This is not 540 suspected corporate manslaughters",
        "Thirty named matters",
        "Corporate_Manslaughter_UK_Draft.docx",
        "Corporate_Manslaughter_and_Corporate_Homicide_Act_2007.pdf",
        "Corporate_Manslaughter_Act_2007_Explanatory_Notes.pdf",
    ]
    missing_justice = [m for m in required_justice if m not in justice]
    if missing_justice:
        raise RuntimeError(f"Justice & Accountability verification failed: {missing_justice}")

    solutions = original_pages["/solutions-now"]
    required_solutions = [
        "P—38",
        "Freedom",
        "to Live",
        "See the actual options",
        "13.4m",
        "25.3m",
        "57%",
        "1.7m",
        "Surviving and living are different conditions.",
        "When does life begin if security always comes later?",
        "A market screen, not an endorsement.",
        "What remaining harm justifies refusal?",
        "One site. One home. Every cost and outcome made public.",
        "Freedom without a lawful place to exist is not freedom.",
        "/solutions-now/evidence",
    ]
    missing_solutions = [m for m in required_solutions if m not in solutions]
    if missing_solutions:
        raise RuntimeError(f"Solutions Now verification failed: {missing_solutions}")

    evidence = original_pages["/solutions-now/evidence"]
    required_evidence = [
        "Read before purchasing",
        "A market screen, not an endorsement.",
        "Complete evidence deck",
        "Slide 1 of 32:",
        "All 32 slides",
        "Every option, number and limitation",
        "No deposit before the complete evidence package exists.",
        "Affordable_Modular_Homes_and_Electric_Mobility_2026_Clear_Prices_v22.pptx",
        "Affordable_Modular_Homes_and_Electric_Mobility_2026_Clear_Prices_v22.pdf",
        "Affordable_Modular_Homes_and_Electric_Mobility_2026_Clear_Prices_v22_Transcript.txt",
        "1601761827603.html",
        "1601105102694.html",
    ]
    missing_evidence = [m for m in required_evidence if m not in evidence]
    if missing_evidence:
        raise RuntimeError(f"Solutions Now evidence verification failed: {missing_evidence}")

    cl17 = original_pages["/climate-technology/emission-transitive-emission"]
    required_cl17 = [
        "P—40",
        "CL17",
        "Emission Transitive Emission",
        "A personal research<br/><em>perspective.</em>",
        "The author’s view · clearly separated from the evidence verdict",
        "Li₂C₂ + 2 H₂O → C₂H₂ + 2 LiOH + heat",
        "2 LiOH + CO₂ → Li₂CO₃ + H₂O",
        "Lithium carbonate does not directly produce the acetylene",
        "I may be wrong, which is precisely why the pathway should be tested openly",
        "I do not seek ownership, control or exclusive rights",
        "CL17_Emission_Transitive_Emission_Research_Package_2026-09-13.zip",
    ]
    missing_cl17 = [m for m in required_cl17 if m not in cl17]
    if missing_cl17:
        raise RuntimeError(f"CL17 publication verification failed: {missing_cl17}")

    climate_index = original_pages["/climate-change-technology"]
    technology_index = original_pages["/climate-technology"]
    rainwater = original_pages["/climate-technology/rainwater-climate-and-rights"]
    for label, page, markers in [
        ("climate change tab", climate_index, ["Climate Change Technology", "P—48", "/climate-technology/rainwater-climate-and-rights", "CL17", "Bubble Butt"]),
        ("climate technology", technology_index, ["Climate Technology", "P—48", "/climate-technology/rainwater-climate-and-rights"]),
        ("rainwater publication", rainwater, ["P—48", "Complete presentation · slide", "/slides/slide-1.webp", "Green_Tank_Rainwater_Climate_and_Rights_2026-09-23.pptx", "5e16a6582a4f9555d12ea1db2a3541f95805e2e07874b9275a5afe2a3d484944"]),
    ]:
        missing = [marker for marker in markers if marker not in page]
        if missing:
            raise RuntimeError(f"{label} content is incomplete: {missing}")

    solution_slide_urls = {u for u in discovered_urls if u.startswith("/solutions-now/slides/")}
    missing_slides = sorted(SOLUTION_SLIDES - solution_slide_urls)
    unexpected_slides = sorted(solution_slide_urls - SOLUTION_SLIDES)
    if missing_slides or unexpected_slides:
        raise RuntimeError(
            f"Solutions Now slide set changed: missing={missing_slides}, unexpected={unexpected_slides}"
        )

    new_publication_markers = {
        "/solutions-now/settlements": ["P—56", "Population, Permission and Sustainability", "all 52 pages", "50,000 is a design choice", "66-page"],
        "/solutions-now/settlements/stories": [book["title"] for book in stories],
        "/solutions-now/settlements/maps/population-and-land-use": ["publication-embedded-document", "/research/UK_Population_and_Land_Use.html"],
        "/solutions-now/settlements/maps/settlement-scenarios": ["publication-embedded-document", "/research/UK_50000_Person_Settlement_Scenarios.html"],
        "/climate-change-technology/local-recycling-and-manufacturing": ["P—54", "nine-slide introduction", "local-recycling-viewer", "local-recycling-explorer", "208"],
        "/climate-change-technology/reflux-it-water": ["P—55", "Nine routes in one report", "Guadeloupe", "GWS-1", "id=\"gws-1\""],
        "/music": ["https://soundcloud.com/thegreentank", "https://www.mixcloud.com/thegreentank/"],
    }
    for route, markers in new_publication_markers.items():
        missing = [marker for marker in markers if marker not in original_pages[route]]
        if missing:
            raise RuntimeError(f"Approved publication markers missing from {route}: {missing}")

    detailed = original_pages["/solutions-now/settlements/detailed-plan"]
    detailed_markers = [
        'id="invitation"', 'id="full-proposal"', 'id="visual-plans"',
        'id="access-model"', 'id="downloads"', 'id="releases"',
        "Current planning clarifications", "sharing is voluntary", "15,000 homes",
        "10,000 litres per home", "complete 11-page Level 2 partnership invitation",
        "Green_Tank_Level_2_Permanent_Settlement_Invitation_Oct2026.pdf",
        "Green_Tank_Foundation_Living_Community_Master_Proposal_v0_2.pdf",
        "GreenTank-v0.2.zip", "Facility_Access_Calculator_v0_2.xlsx",
        "The invitation supersedes the v0.2 two-person-per-home assumption",
    ]
    missing_detailed = [marker for marker in detailed_markers if marker not in detailed]
    if missing_detailed:
        raise RuntimeError(f"Version 100 detailed plan or invitation incomplete: {missing_detailed}")
    if len(re.findall(r'<h2\b[^>]*id="proposal-', detailed)) != 27:
        raise RuntimeError("All 24 proposal chapters, introduction and both appendices are required")
    invitation_route = "/solutions-now/settlements/detailed-plan#invitation"
    for route in ["/solutions-now/settlements", "/library", "/legal", "/sciences/data"]:
        if invitation_route not in original_pages[route]:
            raise RuntimeError(f"Settlement invitation doorway missing from {route}")
    if "/solutions-now/settlements/detailed-plan" not in home:
        raise RuntimeError("Homepage detailed-plan doorway missing")
    print("Version 100 detailed community plan, 27 proposal sections, invitation and relevant doorways verified")

    new_collection_markers = {
        "/": ["Medical", "/medical", "Legal", "/legal", "The sciences", "/sciences", "/legal/cases/economic-coercion", "P—57", "P—58", "P—59", "P—61"],
        "/library": [f"P—{number}" for number in range(57, 62)] + ["/legal/cases/safe-homes", "/legal/cases/economic-coercion"],
        "/medical": ["Medical", "/medical/medicine-safety-and-patient-choice", "/medical/medicines-dependence-withdrawal-and-risks", "/medical/anti-inflammatory-alternatives", "/legal/cases/economic-coercion"],
        "/medical/medicine-safety-and-patient-choice": ["P—57", "6 pages", "Medicine_Safety_Patient_Choice_and_Prohibition_2026-10-19.pdf"],
        "/medical/medicines-dependence-withdrawal-and-risks": ["P—58", "49", "23 pages", "NHS_Medicines_Dependence_Stopping_and_Serious_Risks_2026-10-19.pdf"],
        "/medical/anti-inflammatory-alternatives": ["P—59", "15 pages", "Anti_Inflammatory_Two_Stage_Study_2026-10-13.pdf"],
        "/legal": ["Cases & actions", "/legal/forms-and-contracts", "/legal/cases", "/legal/cases/economic-coercion", "/legal/cases/safe-homes", "The Ladder"],
        "/legal/forms-and-contracts": ["15", "standalone forms and templates", "Download PDF", "Download Word", "Explanation and research", "PRE-ENABLER", "Housing Safety"],
        "/legal/cases": ["EC-01", "P—61", "SH-01", "P—60", "/legal/cases/economic-coercion", "/legal/cases/safe-homes"],
        "/legal/cases/safe-homes": ["P—60", "Safe Homes and Accountability", "74 fillable fields", "26-page", "housing-safety-complaint-form.pdf", "housing-safety-complaint-form.docx", "legislative-submission-and-templates.docx", "action-record"],
        "/legal/cases/economic-coercion": ["P—61", "Justice isn't blind, just obstructed by those with the wealth to afford to manipulate the system.", "40 pages", "19 pages", "action-record", "84 numbered source entries", "45 numbered source entries", "proposal.docx", "justice-is-not-blind.docx"],
        "/sciences": ["Physics", "Biology", "Chemistry", "Data", "/sciences/physics", "/sciences/biology", "/sciences/chemistry", "/sciences/data"],
        "/sciences/physics": ["Physics", "PHANTOM"],
        "/sciences/biology": ["Biology", "research"],
        "/sciences/chemistry": ["Chemistry", "CL17"],
        "/sciences/data": ["Data", "TIME"],
        "/finances": ["/legal/cases/economic-coercion"],
        "/social-technology": ["/legal/cases/economic-coercion"],
    }
    for route, markers in new_collection_markers.items():
        text = html.unescape(original_pages[route])
        visible = re.sub(r"<[^>]*>", "", text)
        missing = [marker for marker in markers if marker not in text and marker not in visible]
        if missing:
            raise RuntimeError(f"Version 98 collection or case incomplete at {route}: {missing}")
    campaign = original_pages["/legal/cases/economic-coercion"]
    for number in range(1, 32):
        if f'id="case-c{number:02d}"' not in campaign:
            raise RuntimeError(f"Economic coercion case C{number:02d} is missing")
    if len(re.findall(r'id="proposal-source-\d+"', campaign)) != 84 or len(re.findall(r'id="evidence-source-\d+"', campaign)) != 45:
        raise RuntimeError("Economic coercion numbered source registers are incomplete")
    print("Version 98 Medical, Legal, Sciences, forms and both Cases entries verified")

    research_urls = {
        normalized
        for match in ATTR_URL_RE.finditer(library)
        if (normalized := normalize_same_origin(match.group("url")))
        and normalized.startswith("/research/")
    }
    removed = sorted(BASELINE_LIBRARY_RESEARCH - research_urls)
    added = sorted(research_urls - BASELINE_LIBRARY_RESEARCH)
    if removed:
        raise RuntimeError(f"Research files were removed unexpectedly: {removed}")
    if added:
        raise RuntimeError(f"Unexpected research files were added: {added}")
    print(f"Approved version {SOURCE_SITE_VERSION} research library file set verified")

    asset_urls = {
        u for u in discovered_urls
        if u.startswith(("/_next/", "/assets/", "/research/", "/simulators/")) or u in PUBLIC_ASSETS
    }
    asset_urls.update(PUBLIC_ASSETS)
    asset_urls.update(research_urls)
    asset_urls.update(EXTRA_BASELINE_PUBLIC_FILES)
    asset_urls.update(SOLUTION_SLIDES)
    asset_urls.update(FAMILY_CENTRE_SLIDES)
    asset_urls.update(RAINWATER_SLIDES)
    asset_urls.update(FASHION_POSTER_FILES)
    asset_urls.update(EGO_IMAGE_FILES)
    # Include every public object pinned from the ZIP, including reader pages
    # and presentation slides not exposed by the initial server-rendered page.
    # Ghostbusters is installed separately from the reviewed portable source
    # by the Pages workflow; its parent link differs from the development Site.
    asset_urls.update(path for path in APPROVED_PUBLIC_SHA256 if not path.startswith("/ghostbusters/"))

    seen: set[str] = set()
    for asset in sorted(asset_urls):
        save_asset(asset, seen)
        if asset.startswith("/research/"):
            print(f"mirrored research file {asset.rsplit('/', 1)[-1]}")

    verify_subspace_snapshot()
    for book in stories:
        for page in book["readerPages"]:
            if page["src"] not in seen or not local_path_for_url(page["src"]).is_file():
                raise RuntimeError(f"Graphic novel reader page missing: {page['src']}")
    recycling_slides = list((OUT / "climate-change-technology/local-recycling-and-manufacturing/slides").glob("slide-*.webp"))
    if len(recycling_slides) != 9:
        raise RuntimeError("All nine local recycling introduction slides are required")
    materials = json.loads((OUT / "research/UK_Materials_Inventory_2026-10-09.json").read_bytes())
    if len(materials["materials"]) != 208:
        raise RuntimeError("The complete 208-record materials inventory is required")
    assert len(EGO_IMAGE_FILES) == 13 and all(local_path_for_url(name).is_file() for name in EGO_IMAGE_FILES)

    for poster, expected_digest in FASHION_POSTER_FILES.items():
        actual_digest = hashlib.sha256(local_path_for_url(poster).read_bytes()).hexdigest()
        if actual_digest != expected_digest:
            raise RuntimeError(f"Fashion Police poster changed unexpectedly: {poster}")

    for asset, expected_sha256 in EXPECTED_CONTENT_SHA256.items():
        data = local_path_for_url(asset).read_bytes()
        actual_sha256 = hashlib.sha256(data).hexdigest()
        if actual_sha256 != expected_sha256:
            raise RuntimeError(
                f"Protected release content checksum mismatch for {asset}: {actual_sha256}"
            )
    print("Protected inherited release-content checksums verified")

    research_dir = OUT / "research"
    research_files = sorted(p for p in research_dir.rglob("*") if p.is_file()) if research_dir.exists() else []
    expected_research_paths = {path for path in APPROVED_PUBLIC_SHA256 if path.startswith("/research/")}
    actual_research_paths = {"/" + path.relative_to(OUT).as_posix() for path in research_files}
    if actual_research_paths != expected_research_paths:
        raise RuntimeError(f"Research folder differs from the approved backup: missing={sorted(expected_research_paths - actual_research_paths)}, extra={sorted(actual_research_paths - expected_research_paths)}")
    expected_research_folder_count = len(expected_research_paths)
    if len(research_files) != expected_research_folder_count:
        raise RuntimeError(
            f"Expected {expected_research_folder_count} public/research files; found {len(research_files)}"
        )

    rainwater_files = sorted((OUT / "climate-technology" / "rainwater-climate-and-rights" / "slides").glob("slide-*.webp"))
    if len(rainwater_files) != 23:
        raise RuntimeError(f"Expected 23 rainwater slide images; found {len(rainwater_files)}")
    if hashlib.sha256((OUT / "research" / "Green_Tank_Rainwater_Climate_and_Rights_2026-09-23.pptx").read_bytes()).hexdigest() != "5e16a6582a4f9555d12ea1db2a3541f95805e2e07874b9275a5afe2a3d484944":
        raise RuntimeError("P—48 source PowerPoint changed")

    simulator_file = OUT / "simulators" / "Buddha_Net_Simulator_Standalone.html"
    if not simulator_file.is_file():
        raise RuntimeError("Standalone Buddha Net simulator was not mirrored")

    stylesheets = sorted(OUT.rglob("*.css"))
    if not stylesheets:
        raise RuntimeError("No stylesheet was mirrored; refusing an unstyled deployment")

    presentation_assets = [
        p for p in OUT.rglob("*")
        if p.is_file() and ("_next" in p.parts or "assets" in p.parts or p.name in {x.lstrip('/') for x in PUBLIC_ASSETS})
    ]
    if not presentation_assets:
        raise RuntimeError("No presentation assets were mirrored; refusing an incomplete deployment")

    # Retain exact prior public build assets so cached pages keep their dependencies.
    for relative_name, expected_digest in APPROVED.get("retained_mirror_files", {}).items():
        data = (SNAPSHOT_ROOT / "retained-mirror" / relative_name).read_bytes()
        if hashlib.sha256(data).hexdigest() != expected_digest:
            raise RuntimeError(f"Retained mirror asset checksum mismatch: {relative_name}")
        destination = OUT / relative_name
        if destination.exists() and destination.read_bytes() != data:
            raise RuntimeError(f"Retained mirror asset collides with current output: {relative_name}")
        write_bytes(destination, data)

    manifest_files = {}
    for path in sorted(p for p in OUT.rglob("*") if p.is_file()):
        rel = path.relative_to(OUT).as_posix()
        manifest_files[rel] = {"bytes": path.stat().st_size, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}

    manifest = {
        "source": BASE,
        "source_site_version": SOURCE_SITE_VERSION,
        "source_release": SOURCE_RELEASE,
        "source_publication_count": SOURCE_PUBLICATION_COUNT,
        "source_commit": SOURCE_COMMIT,
        "approved_public_object_count": len(APPROVED_PUBLIC_SHA256),
        "settlement_graphic_novels": len(stories),
        "settlement_reader_pages": sum(len(book["readerPages"]) for book in stories),
        "local_recycling_slides": len(recycling_slides),
        "materials_inventory_records": len(materials["materials"]),
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "github_pages_prefix": PREFIX,
        "backup_reference": BACKUP_LABEL,
        "backup_reference_sha256": BACKUP_SHA256,
        "backup_digest_record": "SHA-256 verified from the complete approved ZIP",
        "routes": ROUTES,
        "baseline_library_research_count": len(BASELINE_LIBRARY_RESEARCH),
        "library_linked_research_count": len(research_urls),
        "unexpected_library_research": added,
        "public_research_folder_count": len(research_files),
        "standalone_simulator": "simulators/Buddha_Net_Simulator_Standalone.html",
        "subspace_entry": "ai/sub-space/latest.json",
        "subspace_text_entry": "ai/sub-space/text-access/index.html",
        "subspace_plain_text_entry": "ai/sub-space/latest.txt",
        "subspace_operational_origin": SUBSPACE_ORIGIN,
        "subspace_public_link_policy": "absolute_github_only",
        "subspace_local_copy_role": "inherited_recovery",
        "subspace_backup_inheritance": "required",
        "subspace_release": SUBSPACE_CURRENT_RELEASE,
        "subspace_publication_policy": APPROVED["subspace_publication_policy"],
        "subspace_retained_releases": SUBSPACE_RELEASES[:-1],
        "subspace_publication_state_hash": SUBSPACE_PUBLICATION_STATE_HASH,
        "subspace_file_count": sum(
            1 for path in EXTRA_BASELINE_PUBLIC_FILES
            if path.startswith("/ai/sub-space/")
        ),
        "stylesheet_count": len(stylesheets),
        "presentation_asset_count": len(presentation_assets),
        "integrity_markers": required_home + required_ai + required_subspace + required_text_access + required_library,
        "files": manifest_files,
    }
    write_bytes(OUT / "mirror-manifest.json", (json.dumps(manifest, indent=2) + "\n").encode())
    write_bytes(OUT / ".nojekyll", b"")

    print(
        f"ready: {len(ROUTES)} routes, {len(research_urls)} library research files, "
        f"{len(research_files)} total public/research files, "
        f"{len(stylesheets)} stylesheets, {len(presentation_assets)} presentation assets, "
        f"{len(manifest_files)} files"
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # noqa: BLE001
        print(f"mirror failed: {exc}", file=sys.stderr)
        raise

