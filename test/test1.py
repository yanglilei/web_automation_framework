from typing import Dict, Callable

from src.frame.common.constants import ControlCommand, NodeState


class BaseTest:
    def __init__(self):
        self.command_registry: Dict[ControlCommand, Callable] = {}  # 命令注册表
        self.node_id = "xxx0"
        self.state = NodeState.RUNNING


    def register_command(self, cmd_name: ControlCommand) -> Callable:
        """命令注册装饰器：节点子类用该装饰器注册控制命令"""

        def decorator(func: Callable) -> Callable:
            self.command_registry[cmd_name] = func
            return func

        return decorator


    def execute_command(self, cmd_name: ControlCommand, /, *args, **kwargs) -> bool:
        """执行注册的命令（调度器调用入口）"""
        if cmd_name not in self.command_registry:
            print(f"[节点{self.node_id}] 未注册命令：{cmd_name}")
            return False
        try:
            self.command_registry[cmd_name](*args, **kwargs)
            print(f"[节点{self.node_id}] 命令执行成功：{cmd_name}")
            return True
        except Exception as e:
            print(f"[节点{self.node_id}] 命令执行失败：{cmd_name}，错误：{str(e)}")
            return False


class LearningNode(BaseTest):
    def __init__(self):
        super().__init__()
        # 注册所有支持的控制命令（与ControlCommand枚举对应）
        # self._register_builtin_commands()

    def _register_builtin_commands(self):
        """注册内置控制命令：pause/resume/wake_up"""

        @self.register_command(ControlCommand.PAUSE)
        def pause(*args, **kwargs):
            if self.state == NodeState.RUNNING:
                print(f"课程已暂停监视！")
                self.state = NodeState.PAUSED
                print(args)
                print(kwargs)

        @self.register_command(ControlCommand.RESUME)
        def resume():
            if self.state == NodeState.PAUSED:
                self.state = NodeState.RUNNING
                print(f"课程已恢复监视！")


import cv2
import numpy as np


import cv2
import numpy as np


def calculate_slider_distance(bg_img_path, slider_png_path):
    # 1. 读取背景图（普通彩色图）
    bg_img = cv2.imread(bg_img_path)
    if bg_img is None:
        raise FileNotFoundError("背景图读取失败，请检查路径")

    # 2. 读取PNG滑块，保留透明通道 (IMREAD_UNCHANGED 会读取4通道：BGR+Alpha)
    slider_img = cv2.imread(slider_png_path, cv2.IMREAD_UNCHANGED)
    if slider_img is None:
        raise FileNotFoundError("滑块PNG读取失败，请检查路径")

    # 分离颜色通道和透明通道
    slider_bgr = slider_img[:, :, :3]   # BGR三通道颜色
    slider_alpha = slider_img[:, :, 3]  # Alpha透明通道（0=完全透明，255=完全不透明）

    # 3. 通过Alpha通道提取滑块有效区域（去掉周围透明空白）
    # 找到所有非透明像素的坐标
    non_transparent = np.where(slider_alpha > 10)  # 阈值10，过滤半透明边缘
    if len(non_transparent[0]) == 0:
        raise ValueError("滑块图片无有效内容")

    # 计算有效区域的外接矩形
    y_min, y_max = non_transparent[0].min(), non_transparent[0].max()
    x_min, x_max = non_transparent[1].min(), non_transparent[1].max()

    # 4. 去除黄色描边（向内收缩像素，消除边框对匹配的干扰）
    # 黄色描边大概3-5像素，根据实际调整，这里设为4
    border_padding = 0
    y_min += border_padding
    y_max -= border_padding
    x_min += border_padding
    x_max -= border_padding

    # 裁剪出滑块的有效图案（不带透明、不带黄色边框）
    slider_valid = slider_bgr[y_min:y_max, x_min:x_max]
    slider_valid_gray = cv2.cvtColor(slider_valid, cv2.COLOR_BGR2GRAY)
    h, w = slider_valid_gray.shape[:2]

    # 5. 背景图转灰度
    bg_gray = cv2.cvtColor(bg_img, cv2.COLOR_BGR2GRAY)

    # 6. 边缘检测（只匹配形状，消除颜色/亮度差异，适配滑块验证码场景）
    bg_edge = cv2.Canny(bg_gray, 60, 160)
    slider_edge = cv2.Canny(slider_valid_gray, 60, 160)

    # 7. 模板匹配
    # 使用归一化相关系数匹配，值越大匹配度越高
    # result = cv2.matchTemplate(bg_edge, slider_edge, cv2.TM_CCOEFF_NORMED)
    result = cv2.matchTemplate(slider_valid_gray, bg_gray, cv2.TM_CCOEFF_NORMED)
    min_val, max_val, min_loc, max_loc = cv2.minMaxLoc(result)

    # 最佳匹配的左上角坐标
    top_left_x, top_left_y = max_loc
    bottom_right = (top_left_x + w, top_left_y + h)

    # 8. 计算拖动距离（默认滑块初始在最左侧，距离就是缺口的x坐标）
    drag_distance = top_left_x

    # 保存匹配结果图（方便验证）
    cv2.rectangle(bg_img, (top_left_x, top_left_y), bottom_right, (0, 0, 255), 2)
    cv2.imwrite("match_result.png", bg_img)

    return {
        "缺口左上角坐标": (top_left_x, top_left_y),
        "拖动像素距离": drag_distance,
        "匹配置信度": round(max_val, 4),
        "滑块有效尺寸": (w, h)
    }



# 3. 测试（实例属性独立）
if __name__ == "__main__":
    # LearningNode().execute_command(ControlCommand.PAUSE, "sdf", ok="cc")
    # import re
    # remaining_class_hour_desc = """'还差 5.5 学时(必修: 5.5 、选修: 0 )。
    #                 '"""
    # required_hours = re.findall("必修\s*:\s*(\d+\.?\d*)", remaining_class_hour_desc)[0].strip()
    # elective_hours = re.findall("选修\s*:\s*(\d+\.?\d*)", remaining_class_hour_desc)[0].strip()
    # print(required_hours)
    # print(elective_hours)

    # 替换为你本地的图片路径
    LARGE_IMG = 'D:\\PycharmProjects\\webAutomationFramework\\tmp\\13328970022_1.png'  # 附件1大图
    TEMPLATE_IMG = 'D:\\PycharmProjects\\webAutomationFramework\\tmp\\13328970022_2.png'  # 附件2拼图块
    res = calculate_slider_distance(LARGE_IMG, TEMPLATE_IMG)
    print("计算结果：")
    for k, v in res.items():
        print(f"{k}: {v}")