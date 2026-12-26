# Kế hoạch
`keys.py` giữ file `<library>/keys/ai.json` (thư mục 700, file 600). `auto.config.load` chỉ cho nó thư viện nào, nên web, worker và
lệnh có `--config` dùng chung. `ChatConfig.from_preset` hỏi `keys.get`. Constitution lên 1.1.0 vì khoá không còn chỉ đọc từ biến môi trường.
