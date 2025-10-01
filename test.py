import sys
from PySide6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QLineEdit, QPushButton, QMessageBox, QButtonGroup,
    QGroupBox, QPlainTextEdit, QDialog, QFormLayout, QSpinBox, QGridLayout
)
from PySide6.QtCore import QSize

def parse_comma_list(text: str):
    # 쉼표로 구분 + 공백 제거 + 빈값/중복 제거(입력순 유지)
    seen = set()
    out = []
    for part in (text or "").split(","):
        name = part.strip()
        if not name or name in seen:
            continue
        seen.add(name)
        out.append(name)
    return out

def rotate_after(anchor, items):
    """items에서 anchor 다음 사람부터 시작하도록 회전"""
    if not items or anchor not in items:
        return items
    i = items.index(anchor)
    return items[i+1:] + items[:i+1]

def take_cyclic_from(seq, start_idx, k):
    """seq를 원형으로 돌린다고 가정하고 start_idx부터 k개 뽑기"""
    n = len(seq)
    if n == 0 or k <= 0:
        return [], start_idx
    out = []
    idx = start_idx
    for _ in range(k):
        out.append(seq[idx % n])
        idx += 1
    return out, idx

def hhmm_to_minutes(hhmm: str) -> int:
    h, m = map(int, hhmm.split(":"))
    return h * 60 + m

def minutes_to_hhmm(minutes: int) -> str:
    minutes %= (24 * 60)
    h = minutes // 60
    m = minutes % 60
    return f"{h:02d}:{m:02d}"

# ===== 요일별 인원 규칙 =====
DAY_RULES = {
    "Mon-Thu": {"day_count": 5,  "night_count": 10},
    "Fri":     {"day_count": 5,  "night_count": 10},
    "Sat":     {"day_count": 15, "night_count": 10},
    "Sun":     {"day_count": 15, "night_count": 10},
}

# 토/일 주간 출력 상한(번초 수)
DAY_DAY_CAP = {
    "Sat": 14,
    "Sun": 15,
}

# ===== 출력용 시간표기 규칙 =====
# 주간: [DayKey] 근무시간: 시작 ~ 22:00
DAY_START = {
    "Mon-Thu": "06:30",
    "Fri":     "06:30",
    "Sat":     "08:00",
    "Sun":     "07:00",  # 요청 반영: 일요일 주간 시작 07:00
}
# 야간: [DayKey] 근무시간: 22:00 ~ 종료
NIGHT_END = {
    "Mon-Thu": "06:30",
    "Fri":     "08:00",
    "Sat":     "07:30",
    "Sun":     "06:30",
}

class NightSettingsDialog(QDialog):
    """야간근무 설정(몇 번초, 초당 인원수 1~3명)"""
    def __init__(self, parent=None, groups=5, per_group=2):
        super().__init__(parent)
        self.setWindowTitle("야간근무 설정")
        layout = QVBoxLayout(self)

        form = QFormLayout()
        self.spin_groups = QSpinBox()
        self.spin_groups.setRange(1, 50)    # 최대 50번초까지 허용(필요시 조정)
        self.spin_groups.setValue(groups)

        self.spin_per_group = QSpinBox()
        self.spin_per_group.setRange(1, 3)  # 최소 1, 최대 3명
        self.spin_per_group.setValue(per_group)

        form.addRow("몇 번초까지:", self.spin_groups)
        form.addRow("초당 인원수(1~3):", self.spin_per_group)
        layout.addLayout(form)

        btn_row = QHBoxLayout()
        btn_ok = QPushButton("확인")
        btn_cancel = QPushButton("취소")
        btn_ok.clicked.connect(self.accept)
        btn_cancel.clicked.connect(self.reject)
        btn_row.addStretch(1)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(btn_ok)
        layout.addLayout(btn_row)

    def values(self):
        return self.spin_groups.value(), self.spin_per_group.value()

class RosterUI(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("경계작전명령서제작")
        self.resize(QSize(680, 640))  # 출력 영역 + 설정 + 열외그룹 포함

        # 내부 저장
        self.all_members = []             # 전인원 리스트

        # 열외(5종) + 복귀자
        self.ex_sleep = []    # 근무취침
        self.ex_duty = []     # 당직
        self.ex_leave = []    # 휴가
        self.ex_cook = []     # 취사
        self.ex_misc = []     # 기타
        self.return_today_members = []  # 금일 휴가 복귀자 (주간만 열외)

        self.last_member_day = ""         # 주간 마지막 근무자
        self.last_member_night = ""       # 야간 마지막 근무자
        self.selected_day_type = "Mon-Thu"  # 기본값

        # 야간 설정(기본: 5번초, 2명/초)
        self.night_groups = 5
        self.night_per_group = 2

        root = QVBoxLayout(self)
        root.setSpacing(8)

        # --- 전인원 입력 행
        row_all = QHBoxLayout()
        lbl_all = QLabel("전인원")
        self.edit_all = QLineEdit()
        self.edit_all.setPlaceholderText("예: 김철수, 김영희, 홍길동")
        btn_save_all = QPushButton("저장"); btn_save_all.setFixedWidth(60)
        btn_save_all.clicked.connect(self.save_all)
        row_all.addWidget(lbl_all)
        row_all.addWidget(self.edit_all, 1)
        row_all.addWidget(btn_save_all)
        root.addLayout(row_all)

        # --- 열외 입력 묶음 (작게/구분감)
        ex_group = QGroupBox("열외 (카테고리별)")
        ex_group.setStyleSheet("""
            QGroupBox { font-weight: bold; background:#fafafa; border:1px solid #ddd; border-radius:6px; margin-top:6px; }
            QGroupBox::title { subcontrol-origin: margin; left: 8px; padding:0 4px; }
            QLineEdit { height: 24px; font-size: 12px; }
            QLabel { font-size: 12px; color:#444; }
            QPushButton { height: 24px; font-size: 12px; }
        """)
        grid = QGridLayout()
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(6)

        self.edit_ex_sleep = QLineEdit(); self.edit_ex_sleep.setPlaceholderText("근무취침: 김OO, 이OO")
        self.edit_ex_duty  = QLineEdit(); self.edit_ex_duty.setPlaceholderText("당직: 김OO, 이OO")
        self.edit_ex_leave = QLineEdit(); self.edit_ex_leave.setPlaceholderText("휴가(금일 휴가 복귀자를 제외한 휴가자만 작성)")
        self.edit_ex_cook  = QLineEdit(); self.edit_ex_cook.setPlaceholderText("취사: 김OO, 이OO")
        self.edit_ex_misc  = QLineEdit(); self.edit_ex_misc.setPlaceholderText("기타: 김OO, 이OO")

        self.edit_return_today = QLineEdit(); self.edit_return_today.setPlaceholderText("금일 휴가 복귀자: 김OO, 이OO (주간만 열외)")

        # 2열로 배치
        r = 0
        grid.addWidget(QLabel("근무취침"), r, 0); grid.addWidget(self.edit_ex_sleep, r, 1)
        r += 1
        grid.addWidget(QLabel("당직"), r, 0); grid.addWidget(self.edit_ex_duty, r, 1)
        r += 1
        grid.addWidget(QLabel("휴가"), r, 0); grid.addWidget(self.edit_ex_leave, r, 1)
        r += 1
        grid.addWidget(QLabel("취사"), r, 0); grid.addWidget(self.edit_ex_cook, r, 1)
        r += 1
        grid.addWidget(QLabel("기타"), r, 0); grid.addWidget(self.edit_ex_misc, r, 1)
        r += 1
        grid.addWidget(QLabel("금일 휴가 복귀자"), r, 0); grid.addWidget(self.edit_return_today, r, 1)

        # 저장 버튼
        btn_save_ex = QPushButton("열외 저장")
        btn_save_ex.clicked.connect(self.save_ex_groups)
        grid.addWidget(btn_save_ex, r+1, 1)

        ex_group.setLayout(grid)
        root.addWidget(ex_group)

        # --- 선택형 버튼: [월~목] [금] [토] [일]
        day_row = QHBoxLayout()
        day_row.addWidget(QLabel("요일 선택"))
        self.btn_monthu = QPushButton("월~목")
        self.btn_fri = QPushButton("금")
        self.btn_sat = QPushButton("토(전투휴무 다음 평일)")
        self.btn_sun = QPushButton("일(전투휴무 다음 휴일)")
        for b in (self.btn_monthu, self.btn_fri, self.btn_sat, self.btn_sun):
            b.setCheckable(True); b.setMinimumWidth(90)
        self.grp = QButtonGroup(self); self.grp.setExclusive(True)
        self.grp.addButton(self.btn_monthu, 0)
        self.grp.addButton(self.btn_fri, 1)
        self.grp.addButton(self.btn_sat, 2)
        self.grp.addButton(self.btn_sun, 3)
        self.btn_monthu.setChecked(True)
        self.grp.idToggled.connect(self.on_day_toggled)
        for b in (self.btn_monthu, self.btn_fri, self.btn_sat, self.btn_sun):
            day_row.addWidget(b)
        day_row.addStretch(1)
        root.addLayout(day_row)

        # --- 마지막 근무자 입력 (주간 / 야간 각각)
        row_last_day = QHBoxLayout()
        lbl_last_day = QLabel("주간 마지막 근무자")
        self.edit_last_day = QLineEdit()
        self.edit_last_day.setPlaceholderText("예: 김철수")
        btn_save_last_day = QPushButton("저장"); btn_save_last_day.setFixedWidth(60)
        btn_save_last_day.clicked.connect(self.save_last_day)
        row_last_day.addWidget(lbl_last_day)
        row_last_day.addWidget(self.edit_last_day, 1)
        row_last_day.addWidget(btn_save_last_day)
        root.addLayout(row_last_day)

        row_last_night = QHBoxLayout()
        lbl_last_night = QLabel("야간 마지막 근무자")
        self.edit_last_night = QLineEdit()
        self.edit_last_night.setPlaceholderText("예: 김철수")
        btn_save_last_night = QPushButton("저장"); btn_save_last_night.setFixedWidth(60)
        btn_save_last_night.clicked.connect(self.save_last_night)
        row_last_night.addWidget(lbl_last_night)
        row_last_night.addWidget(self.edit_last_night, 1)
        row_last_night.addWidget(btn_save_last_night)
        root.addLayout(row_last_night)

        # 상태 라벨
        self.lbl_status = QLabel("상태: 대기")
        self.lbl_status.setStyleSheet("color: #666;")
        root.addWidget(self.lbl_status)

        # === 하단: 버튼들 ===
        btn_row = QHBoxLayout()
        self.btn_output = QPushButton("출력하기")
        self.btn_output.clicked.connect(self.on_output_clicked)

        self.btn_night_cfg = QPushButton("야간근무 설정")
        self.btn_night_cfg.clicked.connect(self.open_night_settings)

        btn_row.addStretch(1)
        btn_row.addWidget(self.btn_night_cfg)
        btn_row.addWidget(self.btn_output)
        root.addLayout(btn_row)

        # === 출력 영역
        output_row = QHBoxLayout()

        self.grp_week = QGroupBox("주간 근무")
        v_w = QVBoxLayout()
        self.txt_week = QPlainTextEdit()
        self.txt_week.setReadOnly(True)
        self.txt_week.setPlaceholderText("여기에 주간 근무 결과가 표시됩니다.")
        self.txt_week.setMinimumHeight(180)
        v_w.addWidget(self.txt_week)
        self.grp_week.setLayout(v_w)

        self.grp_night = QGroupBox("야간 근무")
        v_n = QVBoxLayout()
        self.txt_night = QPlainTextEdit()
        self.txt_night.setReadOnly(True)
        self.txt_night.setPlaceholderText("여기에 야간 근무 결과가 표시됩니다.")
        self.txt_night.setMinimumHeight(180)
        v_n.addWidget(self.txt_night)
        self.grp_night.setLayout(v_n)

        output_row.addWidget(self.grp_week, 1)
        output_row.addWidget(self.grp_night, 1)

        # 처음엔 숨김
        self.grp_week.setVisible(False)
        self.grp_night.setVisible(False)

        root.addLayout(output_row)

    # ---- 저장 Handlers ----
    def save_all(self):
        self.all_members = parse_comma_list(self.edit_all.text())
        self.lbl_status.setText(f"전인원 저장: {len(self.all_members)}명")
        if not self.all_members:
            QMessageBox.information(self, "알림", "전인원을 입력하세요.")
        else:
            QMessageBox.information(self, "저장 완료",
                                    f"전인원 {len(self.all_members)}명 저장")

    def save_ex_groups(self):
        self.ex_sleep = parse_comma_list(self.edit_ex_sleep.text())
        self.ex_duty  = parse_comma_list(self.edit_ex_duty.text())
        self.ex_leave = parse_comma_list(self.edit_ex_leave.text())
        self.ex_cook  = parse_comma_list(self.edit_ex_cook.text())
        self.ex_misc  = parse_comma_list(self.edit_ex_misc.text())
        self.return_today_members = parse_comma_list(self.edit_return_today.text())

        # 합계 계산(주간 완전열외용): 5종 합집합
        cat_counts = {
            "근무취침": len(self.ex_sleep),
            "당직": len(self.ex_duty),
            "휴가": len(self.ex_leave),
            "취사": len(self.ex_cook),
            "기타": len(self.ex_misc),
            "금일 복귀": len(self.return_today_members),
        }
        msg = (
            "열외 저장 완료\n"
            f"- 근무취침: {cat_counts['근무취침']}명\n"
            f"- 당직: {cat_counts['당직']}명\n"
            f"- 휴가: {cat_counts['휴가']}명\n"
            f"- 취사: {cat_counts['취사']}명\n"
            f"- 기타: {cat_counts['기타']}명\n"
            f"- 금일 휴가 복귀자(주간만 열외): {cat_counts['금일 복귀']}명"
        )
        self.lbl_status.setText("열외 저장 완료")
        QMessageBox.information(self, "저장 완료", msg)

    def save_last_day(self):
        self.last_member_day = self.edit_last_day.text().strip()
        if not self.last_member_day:
            QMessageBox.information(self, "알림", "주간 마지막 근무자를 입력하세요.")
        else:
            QMessageBox.information(self, "저장 완료", f"주간 마지막 근무자: {self.last_member_day}")

    def save_last_night(self):
        self.last_member_night = self.edit_last_night.text().strip()
        if not self.last_member_night:
            QMessageBox.information(self, "알림", "야간 마지막 근무자를 입력하세요.")
        else:
            QMessageBox.information(self, "저장 완료", f"야간 마지막 근무자: {self.last_member_night}")

    # ---- 요일 선택 변화
    def on_day_toggled(self, btn_id: int, checked: bool):
        if not checked:
            return
        mapping = {0: "Mon-Thu", 1: "Fri", 2: "Sat", 3: "Sun"}
        self.selected_day_type = mapping.get(btn_id, "Mon-Thu")
        self.lbl_status.setText(f"선택 요일: {self.selected_day_type}")

    # ---- 야간 설정 팝업
    def open_night_settings(self):
        dlg = NightSettingsDialog(self, groups=self.night_groups, per_group=self.night_per_group)
        if dlg.exec():
            groups, per_group = dlg.values()
            self.night_groups = groups
            self.night_per_group = per_group
            QMessageBox.information(self, "설정 저장",
                                    f"야간 설정이 저장되었습니다.\n"
                                    f"- 몇 번초까지: {self.night_groups}\n"
                                    f"- 초당 인원수: {self.night_per_group}")

    # ---- 출력하기: 규칙 적용해서 주간/야간 칸 채우기
    def on_output_clicked(self):
        # 열외 합집합(완전 열외)
        full_exempt = set(self.ex_sleep + self.ex_duty + self.ex_leave + self.ex_cook + self.ex_misc)
        return_today = set(self.return_today_members)

        # 1) 가용 인원 산정
        # 주간: 전인원 - (완전열외 ∪ 금일복귀)
        available_day = [n for n in self.all_members if n not in full_exempt and n not in return_today]
        # 야간: 전인원 - (완전열외)  (복귀자는 포함)
        available_night = [n for n in self.all_members if n not in full_exempt]

        # 안전장치
        if not available_day:
            available_day = list(self.all_members)
        if not available_night:
            available_night = list(self.all_members)

        # 2) 요일별 인원 규칙
        rule = DAY_RULES.get(self.selected_day_type, DAY_RULES["Mon-Thu"])
        day_cnt = int(rule["day_count"])

        # === 주간: 주간 마지막 근무자 이후부터 회전
        order_day = rotate_after(self.last_member_day, available_day)
        idx_day = 0
        day_list, idx_day = take_cyclic_from(order_day, idx_day, day_cnt)

        # 토/일 상한(번초 수) 강제
        cap = DAY_DAY_CAP.get(self.selected_day_type)
        if cap is not None:
            day_list = day_list[:cap]

        start_str = DAY_START.get(self.selected_day_type, "06:30")
        self.grp_week.setVisible(True)

        if self.selected_day_type in ("Sat", "Sun"):
            # 1시간 단위 시간표시 + "i번초 - xx:xx ~ xx:xx - {이름}"
            cur = hhmm_to_minutes(start_str)
            lines = []
            for i, name in enumerate(day_list, start=1):
                t1 = minutes_to_hhmm(cur)
                t2 = minutes_to_hhmm(cur + 60)
                lines.append(f"{i}번초 - {t1} ~ {t2} - {name}")
                cur += 60
            self.txt_week.setPlainText(
                f"[{self.selected_day_type}] 근무시간: {start_str} ~ 22:00\n\n"
                + "\n".join(lines)
            )
        else:
            # 월~목 / 금: 시간 없이
            day_lines = [f"{i}번초 - {name}" for i, name in enumerate(day_list, start=1)]
            self.txt_week.setPlainText(
                f"[{self.selected_day_type}] 근무시간: {start_str} ~ 22:00\n\n"
                + "\n".join(day_lines)
            )

        # === 야간: 설정값 사용 (몇 번초 × 초당 인원수), 야간 마지막 근무자 기준 회전
        order_night = rotate_after(self.last_member_night, available_night)
        total_needed = self.night_groups * self.night_per_group
        night_list, _ = take_cyclic_from(order_night, 0, total_needed)

        night_lines = []
        idx = 0
        for g in range(1, self.night_groups + 1):
            for _ in range(self.night_per_group):
                name = night_list[idx]
                night_lines.append(f"{g}번초 - {name}")
                idx += 1

        end_str = NIGHT_END.get(self.selected_day_type, "06:30")
        self.grp_night.setVisible(True)
        self.txt_night.setPlainText(
            f"[{self.selected_day_type}] 근무시간: 22:00 ~ {end_str}\n\n"
            + "\n".join(night_lines)
        )

if __name__ == "__main__":
    app = QApplication(sys.argv)
    w = RosterUI()
    w.show()
    sys.exit(app.exec())
