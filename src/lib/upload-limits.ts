// Лимиты загрузки. Источник — shared/upload-limits.json, его же читает backend/uploads.py:
// фронт отсекает файл раньше сервера, и расхождение выглядело бы как «файл не проходит».
import limits from "../../shared/upload-limits.json";

// Потолок одного загружаемого файла.
export const MAX_UPLOAD_MB: number = limits.maxUploadMb;
// Видео — своя планка: ролик на 10 МБ это десять секунд. 60 МБ — потолок одного файла, не весь пин.
export const MAX_VIDEO_MB: number = limits.maxVideoMb;
// Сколько носителей в одном пине.
export const MAX_SLIDES: number = limits.maxSlides;
