from docx import Document
from docx.shared import Pt, Inches
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.oxml.ns import qn
src=r'C:\Users\刘成龙\Desktop\刘成龙_简历_新版_A2A项目.docx'; out=r'D:\A2A\刘成龙_简历_优化版.docx'
d=Document(src); sec=d.sections[0]
sec.top_margin=Inches(.55); sec.bottom_margin=Inches(.55); sec.left_margin=Inches(.68); sec.right_margin=Inches(.68)
# text corrections
repls={
'学历：本科 ｜实习经历一年':'学历：本科  ｜  实习经历：1 年',
'top-20精排':'top-20 精排','12–18 ms分帧':'12–18 ms 分帧','首字时延2500→1985 ms':'首字时延 2500 → 1985 ms','RBAC 三级角色 5 个能力码':'RBAC 三级角色、5 个能力码','max_len=96':'max_len = 96','「问题数 + 漏判 + 把握度」':'“问题数 + 漏判 + 把握度”','「预测—拒识—兜底—复核」':'“预测—拒识—兜底—复核”','长答案「卡住后突然出现」':'长答案“卡住后突然出现”','10 人团队协同交付':'团队协作：10 人团队协同交付'}
for p in d.paragraphs:
    if p.text in repls:
        p.text=repls[p.text]
# section headings
heads={'■ 基本信息':'基本信息','■ 教育背景':'教育背景','■ 专业技能':'专业技能','■ 项目经历':'项目经历'}
for p in d.paragraphs:
    if p.text in heads: p.text=heads[p.text]
# normalize styles and paragraphs
for i,p in enumerate(d.paragraphs):
    p.paragraph_format.line_spacing=1.03
    p.paragraph_format.widow_control=True
    p.paragraph_format.space_after=Pt(1.2)
    for r in p.runs:
        r.font.name='Microsoft YaHei'; r._element.rPr.rFonts.set(qn('w:eastAsia'),'Microsoft YaHei')
        if r.font.size is None: r.font.size=Pt(9.2)
    if p.text in heads.values():
        p.paragraph_format.space_before=Pt(5); p.paragraph_format.space_after=Pt(2); p.paragraph_format.keep_with_next=True
        for r in p.runs: r.bold=True; r.font.size=Pt(11.5)
    if i==0:
        p.alignment=WD_ALIGN_PARAGRAPH.CENTER; p.paragraph_format.space_after=Pt(0)
        for r in p.runs: r.font.size=Pt(22); r.bold=True
    elif i in (1,2):
        p.alignment=WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_after=Pt(2 if i==1 else 5)
    if i in (17,24,34):
        p.paragraph_format.space_before=Pt(4); p.paragraph_format.keep_with_next=True
        p.paragraph_format.tab_stops.add_tab_stop(Inches(6.7), WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.SPACES)
        for r in p.runs: r.font.size=Pt(10.2); r.bold=True if r is p.runs[0] else r.bold
    if i>=9 and p.text.startswith('• '):
        p.paragraph_format.left_indent=Inches(.08); p.paragraph_format.first_line_indent=Inches(-.08)
        # bold label before colon
        txt=p.text
        colon=txt.find('：')
        if colon>1:
            for r in p.runs: r.bold=False
            # rebuild to preserve readable formatting
            p.text='• '+txt[2:colon+1]+txt[colon+1:]
            for j,r in enumerate(p.runs):
                r.font.name='Microsoft YaHei'; r._element.rPr.rFonts.set(qn('w:eastAsia'),'Microsoft YaHei'); r.font.size=Pt(9.2)
            if len(p.runs)>=2: p.runs[1].bold=True
# normalize project title suffix spacing
for idx in (17,24,34):
    p=d.paragraphs[idx]
    p.text=p.text.replace('\u3000','  ｜  ').replace('\t','  ｜  ')
    for r in p.runs:
        r.font.name='Microsoft YaHei'; r._element.rPr.rFonts.set(qn('w:eastAsia'),'Microsoft YaHei'); r.font.size=Pt(10.2); r.bold=True
# fix team line label duplicated from replacement
p=d.paragraphs[41]; p.text='• 团队协作：10 人团队协同交付 24 个模块文件，23 项自检全部通过，端到端可演示。'
for r in p.runs: r.font.name='Microsoft YaHei'; r._element.rPr.rFonts.set(qn('w:eastAsia'),'Microsoft YaHei'); r.font.size=Pt(9.2)
if len(p.runs)>1: p.runs[1].bold=True

d.save(out); print(out)
