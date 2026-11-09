# Pilot SFT Qwen3.5-9B trên A100

Đây là thí nghiệm LoRA/QLoRA với462record đã replay từ212câu nguồn. Chưa xác minh ngữ nghĩa đầy đủ; không gọi kết quả train là tăngPA trước khi chạy lại pipelinevalidation. Không đưa78record pending hoặc11recordSQL chưa replay tương thích vào train.

## Upload và chạy

Copy folder `khoa/drive_upload_lora_a100_v1/khoa/lora_a100` vào `MyDrive/ZAIC/khoa/lora_a100`. Mở `colab_train_lora_a100.ipynb`, chọn A100, dùng runtime mới và Run all. Để `RESUME_RUN_NAME=''` cho run mới. Không cần database, log cũ, model4B hoặc vLLM.

Dataset được tách phần context trùng để giảm dung lượng upload, không dùngZIP và không thay nội dung. Script trênColab tái tạoJSONL rồi kiểmSHA256 khớp byte-for-byte file462record gốc. Model9B tải thẳng về cacheSSD, pin revision `c202236235762e1c871ad0ccb60c8ee5ba337b9a` của runbaseline.

Venvtrain riêng kế thừaTorch đang có trongColab và cài các thư việntrain vào venv. Không sửa môi trường kernel hoặc dùng lại venvvLLM. Phiên bản thực tế được lưu trong `train_environment.log` và `train_config.json`.

Sửa lỗi startup08/11: tạo venv bằng `--without-pip --system-site-packages` để tránh lỗiensurepip. Do kế thừa môi trườngColab, PEFT có thể dò thấytorchao0.10.0 và từchối dù không sử dụngbackendnày. Trainer tắt riêng `is_torchao_available` trongdispatcherTorchAO củaPEFT cho process hiện tại, trước khi nạpmodel; BF16 vàbitsandbytesNF4 vẫn giữ nguyên. Không gỡ hoặc nângtorchao/Torch củaColab. Patch này dành choPEFT0.21.2 đãpin và ghi vào trainconfig. Run lỗi trước khi gắnadapter chưa cóoptimizerstep; dùng tênrunmới nếu chưa cócheckpoint hoàn tất.

## Cấu hình mặc định

Sửa kernel08/11: notebooktrain mới cài `flash-linear-attention==0.6.0`, `fla-core==0.6.0`, `causal-conv1d==1.7.0` trong venvtrain, dùng `--no-build-isolation` và constraint giữ nguyên Torch/Triton/Transformers/PEFT đang có. Causal-conv1d có thể cần build vài phút nếu không có wheel tương thích. Không cài các gói này vào venvvLLM. Trainer nhận `--require_fast_kernels`: trước khi tải9B, kiểm implementation được Transformers chọn thật và chạy CUDAforward/backward cho causalconv cùng GatedDeltaNet. Thiếu gói, lỗiABI, fallbackPyTorch hoặc gradientkhônghữu hạn sẽ dừng, không tiếp tục âm thầm. Lưu `fast_kernel_preflight.json` và version/backend vào trainconfig; smoke modeldài nhất vẫn chạy như cũ. Gói source đã sửa/kiểmCPU, chưa benchmark GPU và không hứa hệ số tăng tốc.

Chỉ dùng bản mới cho **run train mới**. Không cần train lại adapter đã hoàn tất; bước hiện tại vẫn là evaluation. Không thay trainer/environment khi resume checkpoint cũ vì hash/config sẽ khác. Gói evalG4 dùng vLLM và mergeBF16, không cần cài hai thư viện training này.

| Hạng mục | Giá trị |
|---|---|
| A10040 | QLoRA NF4, double quantization, BF16compute |
| A10080 | BF16LoRA |
| LoRA | rank16, alpha32, dropout0.05 |
| Target | Các linear module trong language decoder, bao gồm hybrid projections; không gắnvision/lm_head |
| Epoch | 1 |
| LR | 5e-5, warmup10%, linear decay |
| Batch | microbatch1, tích lũy16record/optimizer step |
| Checkpoint | mỗi10step và cuối epoch, gồmoptimizer/scheduler/RNG |
| Context tối đa | 32768token; report và loại record vượt, không truncate |
| Loss | Chỉ assistant completion vàim_end, không tínhloss trên system/user/schema |
| Cân bằng | Tất cả record được dùng1lần/epoch, lossweight chuẩn hóa để mỗi câu nguồn có tổngtrọng số bằng nhau |

Chỉ có completion, không có reasoning ẩn làmtarget. Template dùng empty-thinking prefix. SFT này học code/finalcompletion; chưa chứng minh cải thiện suy luận thinking-mode của repair. Khi evaluation phải kiểm cả generation/repair trongflow thực tế.

Tokenizer đo độ dài toàn bộ trước khi nạpweights; xem `token_lengths.json`. Nếu có nhiều record vượt32768, chưa được kết luận đang train đủ462record. Điều chỉnh context có thể cần thêmVRAM; không cắt mấtrulebook/schema để épfit.

Trainer dùng `logits_to_keep` để chỉ tạo logits ở vị trí dự đoánassistant, tránh tensorlogits khổng lồ cho toànprompt với vocabulary lớn. Causal shift được thực hiện bằng vị trí prompt_length−1 dự đoán tokenassistant đầu tiên.

Trước optimizerstep, chạy forward/backward trên mẫu dài nhất để kiểmVRAM và gradient. NếuOOM hoặc model không hỗ trợ API cần thiết, dừng và giữlog; không tự động thay dataset/cấu hình. Dùng runmới nếu đổimax_length/mode. Với462record giữ đủ, mộtepoch có29optimizerstep; đây chưa phải benchmark thời gianGPU.

## Kết quả và resume

Kết quả: `MyDrive/ZAIC/khoa/results/lora_a100_<timestamp>/adapter_final/`.

- `token_lengths.json`: token từngrecord và cácrecord bị loại vìquádài.
- `backward_smoke.json`: loss, thời gian vàpeakVRAM trên mẫu dài nhất.
- `training_log.jsonl`: loss/LR/thời gian mỗi optimizerstep.
- `checkpoint-XXXX/`: adapter, tokenizer, optimizerstate và completionmarker.
- `train_status.json`: completed chỉ sau khi saveadapter, loadlại và forward hữu hạn.

Nếu bịngắt saucheckpoint, điền tênrun cũ vàoRESUME_RUN_NAME vàRunall. Chỉ checkpoint có `checkpoint_state.json` mới được coi là hoàn tất. Config/source/model/data/version phải khớp; không tựresume checkpointdangghi. Nếu chưa cócheckpoint, tạo runmới. NotebookflushDrive và trảGPU ởcuối trainingcell, cảkhi trainingfail.

## Đánh giá sau train

Trainloss giảm không phải PA tăng. Giữ baselinevalidation631 ởPA0.922345, nhóm139câu đi code ởPA0.647482. Chạy lại validation460 bằng cùngflow/seed/ngân sách, ghép171direct và đối chiếu cùngID; đo cảcandidateoracle/family vàPA. Adapter chưa được tích hợp vào notebookvLLM hiện tại: không chạy notebookbaseline rồi tưởng nó đang dùngadapter.

QLoRA là cách huấn luyện: lúcdeploy có thể áp adapter lênbaseBF16. Cần kiểm adapter-serving đối vớiQwen3.5hybrid hoặc mergeadapter thànhcheckpointBF16 trước khi đánh giá. Gói này thực hiệntraining vàloadlạiadapter; không tuyên bố đã hoàn tất serving/evaluationGPU.

## Nguồn kỹ thuật

- [Qwen3.5 Transformers model/API](https://huggingface.co/docs/transformers/model_doc/qwen3_5): kiến trúc vàlogits_to_keep.
- [PEFT LoRA](https://huggingface.co/docs/peft/main/en/developer_guides/lora).
- [Bitsandbytes QLoRA/NF4](https://huggingface.co/docs/transformers/quantization/bitsandbytes).
- [Chat template chính chủ](https://huggingface.co/Qwen/Qwen3.5-9B/blob/main/chat_template.jinja).

Code đã có kiểm thửCPU và kiểm tra package; chưa chạy forward/backward trênA100 thật. Không đảm bảofit hoặc thời gian trước khi smokeGPU thực tế hoàn tất.
