from typing import TYPE_CHECKING

from src._lazy_exports import resolve_export as _resolve_export

if TYPE_CHECKING:
    # 让冻结构建收集插件可能通过包入口导入的模块。
    from . import async_utils, basic, batch_no_utils, clazz_utils, coze_api, crypto_utils
    from . import doc_utils, hardware_finger_utils, image_utils, jwt_utils, ocr_utils, process_utils
    from . import qiniu_utils, rsa_key_utils, slider_gap_detector, slider_verify_utils
    from . import smtedu_sign_utils, sys_path_utils, upload_file_utils, utils

_MODULE_EXPORTS = {
    '.async_utils': ('get_event_loop_safely',),
    '.basic': ('mask_username', 'is_id_no', 'is_phone_no'),
    '.batch_no_utils': ('generate_batch_number', 'generate_batch_number_distributed'),
    '.clazz_utils': ('ClazzUtils',),
    '.coze_api': ('CozeAPI', 'AsyncCozeAgent', 'AsyncCozeAPI', 'CommonEDUAgent', 'CommonHNKFAgent'),
    '.crypto_utils': ('TripleDESCryptor', 'MACUtils', 'Md5Utils', 'CryptoUtil', 'RSAUtils'),
    '.doc_utils': ('DocReader',),
    '.hardware_finger_utils': ('HardwareFingerprint',),
    '.image_utils': ('auto_crop_image', 'base64_to_image', 'crop_image', 'cv2_imread', 'cv2_imwrite'),
    '.jwt_utils': ('JWTPayload', 'SignatureUtils'),
    '.ocr_utils': ('MyDdddOcr',),
    '.process_utils': ('ProcessUtils',),
    '.qiniu_utils': ('UploadFileOperator', 'FileOperatorResult', 'QiniuService'),
    '.rsa_key_utils': ('RSAKeyUtils',),
    '.slider_gap_detector': ('SliderGapDetector', 'GapResult', 'DetectorConfig'),
    '.slider_verify_utils': ('SliderVerifyUtils',),
    '.smtedu_sign_utils': ('SMTEduSignUtils', 'RequestMethod'),
    '.sys_path_utils': ('PROJECT_DIR_NAME', 'SysPathUtils', 'PathUtils'),
    '.upload_file_utils': ('UploadLocalFile',),
    '.utils': (
        'has_reached_time', 'clear_doubling_down_info_at_special_time', 'BetRuleType', 'BetInfo',
        'find_missing_piece_x', 'DateUtils',
    ),
}
_EXPORTS = {name: module for module, names in _MODULE_EXPORTS.items() for name in names}
__all__ = tuple(_EXPORTS)


def __getattr__(name):
    return _resolve_export(name, globals(), _EXPORTS)
