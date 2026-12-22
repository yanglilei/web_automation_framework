from datetime import datetime

from PyQt5.QtCore import QDateTime
from PyQt5.QtWidgets import (
    QHBoxLayout, QGroupBox,
    QLabel, QLineEdit, QPushButton, QComboBox, QSpinBox, QDateTimeEdit,
    QStackedWidget, QCheckBox, QGridLayout, QMessageBox, QTextEdit, QDoubleSpinBox
)
from PyQt5.QtWidgets import QMainWindow, QWidget, QVBoxLayout
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from apscheduler.util import astimezone


class TaskSchedulerWidget(QWidget):
    """
    简化版定时任务配置UI组件
    包含：间隔任务、可视化简单定时、支持全参数的Cron简易模式
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        # 常用时区列表
        self.common_timezones = [
            "Asia/Shanghai", "Asia/Beijing", "Asia/Hong_Kong",
            "Asia/Tokyo", "Asia/Seoul", "Europe/London",
            "Europe/Paris", "America/New_York", "America/Los_Angeles"
        ]
        self.task_config = {}  # 存储最终的任务配置
        self.init_ui()

    def init_ui(self):
        # 主布局
        main_layout = QVBoxLayout(self)

        # 1. 任务基本信息
        basic_group = QGroupBox("任务基本信息")
        basic_layout = QGridLayout(basic_group)

        basic_layout.addWidget(QLabel("任务名称:"), 0, 0)
        self.task_name_edit = QLineEdit()
        self.task_name_edit.setPlaceholderText("请输入任务名称（必填）")
        basic_layout.addWidget(self.task_name_edit, 0, 1)

        basic_layout.addWidget(QLabel("任务描述:"), 1, 0)
        self.task_desc_edit = QTextEdit()
        self.task_desc_edit.setMaximumHeight(60)
        self.task_desc_edit.setPlaceholderText("可选：描述任务的具体功能")
        basic_layout.addWidget(self.task_desc_edit, 1, 1)

        main_layout.addWidget(basic_group)

        # 2. 触发器类型选择
        trigger_layout = QHBoxLayout()
        trigger_layout.addWidget(QLabel("触发器类型:"))
        self.trigger_combo = QComboBox()
        self.trigger_combo.addItems([
            "间隔任务（固定频率）",
            "简单定时（可视化配置）",
            "Cron任务（全参数）"
        ])
        self.trigger_combo.currentIndexChanged.connect(self.switch_trigger_widget)
        trigger_layout.addWidget(self.trigger_combo)
        trigger_layout.addStretch()
        main_layout.addLayout(trigger_layout)

        # 3. 触发器配置堆叠窗口
        self.stacked_widget = QStackedWidget()

        # 3.1 间隔任务配置（IntervalTrigger）
        interval_widget = QWidget()
        interval_layout = QGridLayout(interval_widget)
        interval_layout.addWidget(QLabel("间隔类型:"), 0, 0)
        self.interval_type = QComboBox()
        self.interval_type.addItems(["秒", "分钟", "小时", "天", "周"])
        interval_layout.addWidget(self.interval_type, 0, 1)

        interval_layout.addWidget(QLabel("间隔数量:"), 1, 0)
        self.interval_value = QSpinBox()
        self.interval_value.setMinimum(1)
        self.interval_value.setValue(1)
        interval_layout.addWidget(self.interval_value, 1, 1)

        interval_layout.addWidget(QLabel("是否立即执行:"), 2, 0)
        self.immediate_check = QCheckBox()
        self.immediate_check.setChecked(True)
        interval_layout.addWidget(self.immediate_check, 2, 1)
        self.stacked_widget.addWidget(interval_widget)

        # 3.2 简单定时（可视化Cron配置）
        simple_cron_widget = QWidget()
        self.simple_cron_layout = QGridLayout(simple_cron_widget)

        # 时分秒配置
        self.simple_cron_layout.addWidget(QLabel("执行时间:"), 0, 0)
        time_layout = QHBoxLayout()
        self.hour_spin = QSpinBox()
        self.hour_spin.setRange(0, 23)
        self.minute_spin = QSpinBox()
        self.minute_spin.setRange(0, 59)
        self.second_spin = QSpinBox()
        self.second_spin.setRange(0, 59)
        self.second_spin.setValue(0)
        time_layout.addWidget(QLabel("时:"))
        time_layout.addWidget(self.hour_spin)
        time_layout.addWidget(QLabel("分:"))
        time_layout.addWidget(self.minute_spin)
        time_layout.addWidget(QLabel("秒:"))
        time_layout.addWidget(self.second_spin)
        self.simple_cron_layout.addLayout(time_layout, 0, 1)

        # 重复周期
        self.simple_cron_layout.addWidget(QLabel("重复周期:"), 1, 0)
        self.period_combo = QComboBox()
        self.period_combo.addItems(["每天", "每周", "每月"])
        self.period_combo.currentIndexChanged.connect(self.switch_period_options)
        self.simple_cron_layout.addWidget(self.period_combo, 1, 1)

        # 每周/每月选项（默认隐藏）
        self.week_group = QWidget()
        week_layout = QHBoxLayout(self.week_group)
        week_layout.addWidget(QLabel("星期:"))
        self.week_days = []
        for day in ["一", "二", "三", "四", "五", "六", "日"]:
            cb = QCheckBox(day)
            self.week_days.append(cb)
            week_layout.addWidget(cb)
        self.simple_cron_layout.addWidget(self.week_group, 2, 1)
        self.week_group.hide()

        self.month_group = QWidget()
        month_layout = QHBoxLayout(self.month_group)
        month_layout.addWidget(QLabel("日期:"))
        self.day_spin = QSpinBox()
        self.day_spin.setRange(1, 31)
        month_layout.addWidget(self.day_spin)
        self.simple_cron_layout.addWidget(self.month_group, 2, 1)
        self.month_group.hide()

        # 扩展参数
        ext_layout = QGridLayout()
        ext_layout.addWidget(QLabel("开始时间:"), 0, 0)
        self.simple_start_date = QDateTimeEdit()
        self.simple_start_date.setDateTime(QDateTime.currentDateTime())
        self.simple_start_date.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
        self.simple_start_date.setFixedWidth(180)  # 修复布局不一致问题
        self.simple_start_null = QCheckBox("不设置")
        self.simple_start_null.setChecked(True)
        start_layout = QHBoxLayout()
        start_layout.addWidget(self.simple_start_date)
        start_layout.addWidget(self.simple_start_null)
        ext_layout.addLayout(start_layout, 0, 1)

        ext_layout.addWidget(QLabel("结束时间:"), 1, 0)
        self.simple_end_date = QDateTimeEdit(QDateTime.currentDateTime().addDays(7))
        self.simple_end_date.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
        self.simple_end_date.setFixedWidth(180)
        self.simple_end_null = QCheckBox("不设置")
        self.simple_end_null.setChecked(True)
        end_row = QHBoxLayout()
        end_row.addWidget(self.simple_end_date)
        end_row.addWidget(self.simple_end_null)
        ext_layout.addLayout(end_row, 1, 1)

        ext_layout.addWidget(QLabel("时区:"), 2, 0)
        self.simple_timezone = QComboBox()
        self.simple_timezone.addItems(["系统默认"] + self.common_timezones)
        self.simple_timezone.setFixedWidth(180)
        ext_layout.addWidget(self.simple_timezone, 2, 1)
        self.simple_cron_layout.addLayout(ext_layout, 3, 0, 1, 2)
        self.stacked_widget.addWidget(simple_cron_widget)

        # 3.3 Cron任务-简易模式（支持全参数）
        cron_widget = QWidget()
        cron_layout = QGridLayout(cron_widget)

        # 全参数配置区
        param_group = QGroupBox("Cron全参数配置（选填）")
        param_layout = QGridLayout(param_group)

        # 核心字段（常用）
        core_fields = [
            ("秒(second)", "0-59 或 * 或 */5", "second"),
            ("分(minute)", "0-59 或 * 或 */30", "minute"),
            ("时(hour)", "0-23 或 *", "hour"),
            ("日(day)", "1-31 或 *", "day"),
            ("月(month)", "1-12 或 *", "month"),
            ("星期(day_of_week)", "0-6(0=周一) 或 *", "day_of_week"),
            ("年(year)", "4位数字 或 *", "year")
        ]

        self.cron_fields = {}
        for i, (label, placeholder, field_name) in enumerate(core_fields):
            param_layout.addWidget(QLabel(label), i // 2, (i % 2) * 2)
            edit = QLineEdit()
            edit.setPlaceholderText(placeholder)
            self.cron_fields[field_name] = edit
            param_layout.addWidget(edit, i // 2, (i % 2) * 2 + 1)

        # 扩展参数
        param_layout.addWidget(QLabel("开始时间(start_date):"), 4, 0)
        self.cron_start_date = QDateTimeEdit()
        self.cron_start_date.setDateTime(QDateTime.currentDateTime())
        self.cron_start_date.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
        self.cron_start_null = QCheckBox("不设置")
        self.cron_start_null.setChecked(True)
        start_layout = QHBoxLayout()
        start_layout.addWidget(self.cron_start_date)
        start_layout.addWidget(self.cron_start_null)
        param_layout.addLayout(start_layout, 4, 1)

        param_layout.addWidget(QLabel("结束时间(end_date):"), 5, 0)
        self.cron_end_date = QDateTimeEdit()
        self.cron_end_date.setDateTime(QDateTime.currentDateTime().addDays(7))
        self.cron_end_date.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
        self.cron_end_null = QCheckBox("不设置")
        self.cron_end_null.setChecked(True)
        end_layout = QHBoxLayout()
        end_layout.addWidget(self.cron_end_date)
        end_layout.addWidget(self.cron_end_null)
        param_layout.addLayout(end_layout, 5, 1)

        param_layout.addWidget(QLabel("时区(timezone):"), 6, 0)
        self.cron_timezone = QComboBox()
        self.cron_timezone.addItems(["系统默认"] + self.common_timezones)
        self.cron_timezone.setFixedWidth(180)
        param_layout.addWidget(self.cron_timezone, 6, 1)

        # 抖动时间（保留但默认隐藏）
        self.cron_jitter = QDoubleSpinBox()
        self.cron_jitter.setRange(0, 3600)
        self.cron_jitter.setDecimals(1)
        self.cron_jitter.setValue(0)
        self.cron_jitter_null = QCheckBox("不设置")
        self.cron_jitter_null.setChecked(True)
        jitter_layout = QHBoxLayout()
        jitter_layout.addWidget(self.cron_jitter)
        jitter_layout.addWidget(self.cron_jitter_null)

        cron_layout.addWidget(param_group, 0, 0, 1, 2)
        self.stacked_widget.addWidget(cron_widget)  # 修复：添加完整的cron_widget而非param_group

        main_layout.addWidget(self.stacked_widget)

        # 4. 操作按钮
        btn_layout = QHBoxLayout()
        self.generate_btn = QPushButton("生成任务配置")
        self.generate_btn.clicked.connect(self.generate_task_config)
        self.reset_btn = QPushButton("重置当前配置")  # 修改按钮文字更清晰
        self.reset_btn.clicked.connect(self.reset_form)
        self.reset_all_btn = QPushButton("重置全部")  # 新增重置全部按钮
        self.reset_all_btn.clicked.connect(self.reset_all_form)
        btn_layout.addWidget(self.generate_btn)
        btn_layout.addWidget(self.reset_btn)
        btn_layout.addWidget(self.reset_all_btn)
        btn_layout.addStretch()
        main_layout.addLayout(btn_layout)

        # 5. 配置结果展示
        result_group = QGroupBox("生成的任务配置（可直接使用）")
        result_layout = QVBoxLayout(result_group)
        self.result_edit = QTextEdit()
        self.result_edit.setReadOnly(True)
        result_layout.addWidget(self.result_edit)
        main_layout.addWidget(result_group)

        main_layout.addStretch()
        self.setLayout(main_layout)
        self.setWindowTitle("定时任务配置器（简化版）")
        self.resize(700, 650)

    def switch_trigger_widget(self, index):
        """切换不同触发器的配置界面"""
        self.stacked_widget.setCurrentIndex(index)

    def switch_period_options(self, index):
        """切换简单定时的周期选项"""
        self.week_group.hide()
        self.month_group.hide()
        if index == 1:  # 每周
            self.week_group.show()
        elif index == 2:  # 每月
            self.month_group.show()

    def validate_basic_info(self):
        """验证基本信息"""
        if not self.task_name_edit.text().strip():
            QMessageBox.warning(self, "验证失败", "任务名称不能为空！")
            return False
        return True

    def generate_task_config(self):
        """生成任务配置字典"""
        if not self.validate_basic_info():
            return

        # 基础配置
        self.task_config = {
            "name": self.task_name_edit.text().strip(),
            "description": self.task_desc_edit.toPlainText().strip(),
            "trigger_type": self.trigger_combo.currentText(),
            "trigger": None,
            "trigger_params": {},
            "code_example": ""
        }

        try:
            current_index = self.trigger_combo.currentIndex()

            if current_index == 0:  # 间隔任务
                interval_map = {"秒": "seconds", "分钟": "minutes", "小时": "hours", "天": "days", "周": "weeks"}
                interval_type = interval_map[self.interval_type.currentText()]
                interval_value = self.interval_value.value()

                self.task_config["trigger"] = IntervalTrigger(**{interval_type: interval_value})
                self.task_config["trigger_params"] = {
                    interval_type: interval_value,
                    "immediate": self.immediate_check.isChecked()
                }
                self.task_config["code_example"] = f"""
# 间隔任务配置
trigger = IntervalTrigger(
    {interval_type}={interval_value}
)
"""

            elif current_index == 1:  # 简单定时（可视化）
                # 基础时间参数
                hour = self.hour_spin.value()
                minute = self.minute_spin.value()
                second = self.second_spin.value()
                period = self.period_combo.currentText()

                # 构建Cron参数
                cron_kwargs = {
                    "second": second,
                    "minute": minute,
                    "hour": hour
                }

                # 周期参数
                if period == "每周":
                    selected_days = []
                    for i, cb in enumerate(self.week_days):
                        if cb.isChecked():
                            selected_days.append(i + 1)  # 1-7对应周一到周日
                    if not selected_days:
                        QMessageBox.warning(self, "验证失败", "请选择每周执行的星期！")
                        return
                    cron_kwargs["day_of_week"] = ",".join(map(str, selected_days))
                elif period == "每月":
                    cron_kwargs["day"] = self.day_spin.value()

                # 时间范围参数
                if not self.simple_start_null.isChecked():
                    cron_kwargs["start_date"] = self.simple_start_date.dateTime().toPyDateTime()
                if not self.simple_end_null.isChecked():
                    cron_kwargs["end_date"] = self.simple_end_date.dateTime().toPyDateTime()

                # 时区参数
                tz = self.simple_timezone.currentText()
                if tz != "系统默认":
                    cron_kwargs["timezone"] = astimezone(tz)

                # 生成触发器
                self.task_config["trigger"] = CronTrigger(**cron_kwargs)
                self.task_config["trigger_params"] = {
                    "time": f"{hour:02d}:{minute:02d}:{second:02d}",
                    "period": period,
                    "time_range": {
                        "start_date": cron_kwargs.get("start_date", "未设置"),
                        "end_date": cron_kwargs.get("end_date", "未设置")
                    },
                    "timezone": tz
                }

                # 生成代码示例
                kwargs_lines = []
                for k, v in cron_kwargs.items():
                    if isinstance(v, int):
                        kwargs_lines.append(f"{k}={v}")
                    elif isinstance(v, str):
                        kwargs_lines.append(f"{k}='{v}'")
                    elif isinstance(v, datetime):
                        kwargs_lines.append(f"{k}='{v.strftime('%Y-%m-%d %H:%M:%S')}'")
                    else:
                        kwargs_lines.append(f"{k}='{v}'")
                kwargs_str = ",\n    ".join(kwargs_lines)

                self.task_config["code_example"] = f"""
# 可视化Cron任务配置
trigger = CronTrigger(
    {kwargs_str}
)
"""

            elif current_index == 2:  # Cron任务（全参数）
                # 收集核心字段参数
                cron_kwargs = {}
                field_errors = []
                for field_name, edit in self.cron_fields.items():
                    value = edit.text().strip()
                    if value:
                        # 基础格式校验
                        try:
                            if field_name in ["second", "minute", "hour", "day", "month", "day_of_week"]:
                                if value != "*" and not any(c in value for c in ["*", "-", "/", ","]):
                                    int(value)
                            cron_kwargs[field_name] = value
                        except:
                            field_errors.append(f"{field_name}：{value}（格式错误）")

                if field_errors:
                    QMessageBox.warning(self, "验证失败", f"字段格式错误：{'; '.join(field_errors)}")
                    return

                # 验证至少有一个核心字段
                if not cron_kwargs:
                    QMessageBox.warning(self, "验证失败", "至少配置一个核心时间字段（秒/分/时/日/月/周/年）！")
                    return

                # 时间范围参数
                if not self.cron_start_null.isChecked():
                    cron_kwargs["start_date"] = self.cron_start_date.dateTime().toPyDateTime()
                if not self.cron_end_null.isChecked():
                    cron_kwargs["end_date"] = self.cron_end_date.dateTime().toPyDateTime()

                # 时区参数
                tz = self.cron_timezone.currentText()
                if tz != "系统默认":
                    cron_kwargs["timezone"] = astimezone(tz)

                # 生成触发器
                self.task_config["trigger"] = CronTrigger(**cron_kwargs)
                self.task_config["trigger_params"] = {
                    "core_fields": cron_kwargs,
                    "time_range": {
                        "start_date": cron_kwargs.get("start_date", "未设置"),
                        "end_date": cron_kwargs.get("end_date", "未设置")
                    },
                    "timezone": tz
                }

                # 生成代码示例
                kwargs_lines = []
                for k, v in cron_kwargs.items():
                    if isinstance(v, str):
                        kwargs_lines.append(f"{k}='{v}'")
                    elif isinstance(v, datetime):
                        kwargs_lines.append(f"{k}='{v.strftime('%Y-%m-%d %H:%M:%S')}'")
                    else:
                        kwargs_lines.append(f"{k}={v}")
                kwargs_str = ",\n    ".join(kwargs_lines)

                self.task_config["code_example"] = f"""
# Cron全参数配置
trigger = CronTrigger(
    {kwargs_str}
)
"""

            # 展示结果
            self.show_config_result()

        except ValueError as ve:
            QMessageBox.warning(self, "参数错误", f"Cron参数配置错误：{str(ve)}")
        except Exception as e:
            QMessageBox.critical(self, "生成失败", f"配置生成出错：{str(e)}")

    def show_config_result(self):
        """展示生成的配置结果"""
        # 格式化参数
        params_str = ""
        for k, v in self.task_config['trigger_params'].items():
            if isinstance(v, dict):
                params_str += f"\n  {k}:"
                for sk, sv in v.items():
                    params_str += f"\n    {sk}: {sv}"
            else:
                params_str += f"\n  {k}: {v}"

        result_text = f"""=== 任务基本信息 ===
名称：{self.task_config['name']}
描述：{self.task_config['description'] or '无'}
触发器类型：{self.task_config['trigger_type']}

=== 触发器参数 ==={params_str}

=== 触发器对象 ===
{repr(self.task_config['trigger'])}

=== 直接可用的代码示例 ===
{self.task_config['code_example']}

# 任务添加示例
from apscheduler.schedulers.qt import QtScheduler

# 初始化调度器
scheduler = QtScheduler()
scheduler.start()

# 定义任务函数
def your_task_function():
    # 你的任务逻辑
    print("任务执行中...")

# 添加任务
scheduler.add_job(
    func=your_task_function,
    trigger={self.task_config['trigger']},
    id="{self.task_config['name']}",
    name="{self.task_config['name']}",
    replace_existing=True
)
"""
        self.result_edit.setText(result_text)

    def reset_form(self):
        """仅重置当前选中的触发器类型对应的组件（核心优化）"""
        current_index = self.trigger_combo.currentIndex()
        # 仅清空结果展示区，保留任务名称和描述
        self.result_edit.clear()

        if current_index == 0:  # 间隔任务
            self.interval_type.setCurrentIndex(0)
            self.interval_value.setValue(1)
            self.immediate_check.setChecked(True)

        elif current_index == 1:  # 简单定时
            self.hour_spin.setValue(0)
            self.minute_spin.setValue(0)
            self.second_spin.setValue(0)
            self.period_combo.setCurrentIndex(0)
            self.week_group.hide()
            self.month_group.hide()
            for cb in self.week_days:
                cb.setChecked(False)
            self.day_spin.setValue(1)
            self.simple_start_date.setDateTime(QDateTime.currentDateTime())
            self.simple_start_null.setChecked(True)
            self.simple_end_date.setDateTime(QDateTime.currentDateTime().addDays(7))
            self.simple_end_null.setChecked(True)
            self.simple_timezone.setCurrentIndex(0)

        elif current_index == 2:  # Cron任务
            for edit in self.cron_fields.values():
                edit.clear()
            self.cron_start_date.setDateTime(QDateTime.currentDateTime())
            self.cron_start_null.setChecked(True)
            self.cron_end_date.setDateTime(QDateTime.currentDateTime().addDays(7))
            self.cron_end_null.setChecked(True)
            self.cron_timezone.setCurrentIndex(0)  # 修复：重置为默认值而非清空
            # 抖动时间重置
            self.cron_jitter.setValue(0)
            self.cron_jitter_null.setChecked(True)

    def reset_all_form(self):
        """重置所有表单（保留原有完整重置功能）"""
        # 基本信息
        self.task_name_edit.clear()
        self.task_desc_edit.clear()
        self.trigger_combo.setCurrentIndex(0)

        # 间隔任务
        self.interval_type.setCurrentIndex(0)
        self.interval_value.setValue(1)
        self.immediate_check.setChecked(True)

        # 简单定时
        self.hour_spin.setValue(0)
        self.minute_spin.setValue(0)
        self.second_spin.setValue(0)
        self.period_combo.setCurrentIndex(0)
        self.week_group.hide()
        self.month_group.hide()
        for cb in self.week_days:
            cb.setChecked(False)
        self.day_spin.setValue(1)
        self.simple_start_date.setDateTime(QDateTime.currentDateTime())
        self.simple_start_null.setChecked(True)
        self.simple_end_date.setDateTime(QDateTime.currentDateTime().addDays(7))
        self.simple_end_null.setChecked(True)
        self.simple_timezone.setCurrentIndex(0)

        # Cron任务
        for edit in self.cron_fields.values():
            edit.clear()
        self.cron_start_date.setDateTime(QDateTime.currentDateTime())
        self.cron_start_null.setChecked(True)
        self.cron_end_date.setDateTime(QDateTime.currentDateTime().addDays(7))
        self.cron_end_null.setChecked(True)
        self.cron_timezone.setCurrentIndex(0)  # 修复：重置为默认值而非清空
        self.cron_jitter.setValue(0)
        self.cron_jitter_null.setChecked(True)

        # 结果清空
        self.result_edit.clear()
        self.task_config = {}

    def get_task_config(self):
        """获取最终的任务配置（供外部调用）"""
        return self.task_config.copy()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        central_widget = QWidget()
        layout = QVBoxLayout(central_widget)

        # 添加定时任务配置组件
        self.scheduler_widget = TaskSchedulerWidget()
        layout.addWidget(self.scheduler_widget)

        # 添加确认按钮，获取配置
        confirm_btn = QPushButton("确认添加任务")
        confirm_btn.clicked.connect(self.on_confirm)
        layout.addWidget(confirm_btn)

        self.setCentralWidget(central_widget)

    def on_confirm(self):
        # 获取用户配置的任务信息
        task_config = self.scheduler_widget.get_task_config()
        if task_config:
            # 在这里将任务添加到APScheduler
            # scheduler.add_job(func=your_func, **task_config)
            print("任务配置：", task_config)


if __name__ == "__main__":
    import sys
    from PyQt5.QtWidgets import QApplication

    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec_())
