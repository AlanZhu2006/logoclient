# LoGoPlanner 低延迟 RGB-D 客户端

这个仓库提供一个面向 LoGoPlanner 推理服务的低延迟 RGB-D 采集端客户端，用于从 ROS topic 读取 RGB 和深度数据，并以尽量低的链路延迟发送到推理端。

## 功能特性

- 仅依赖 ROS topic 输入，不依赖 RealSense SDK
- 发送前先压缩，RGB 使用 JPEG，Depth 使用 16-bit PNG
- latest-frame-only 策略，固定队列深度为 1
- 优先支持 HTTP fast 模式：`POST /navigator_reset` 和 `POST /pointgoal_step_fast`
- 预留 ZMQ transport 抽象，便于后续切换到更低延迟链路
- 记录客户端与服务端耗时统计
- 支持保存最新结果到 `latest_result.json`

## 目录结构

```text
client/
  camera_ros.py
  config.py
  encoder.py
  latest_frame_buffer.py
  main.py
  metrics.py
  transport_base.py
  transport_http_fast.py
  transport_zmq.py
  types.py
requirements.txt
```

## 安装

ROS 相关 Python 包来自你的 ROS 环境，不通过 `requirements.txt` 安装。

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

运行前需要先 `source` ROS 环境，确保 `rospy`、`sensor_msgs`、`message_filters`、`cv_bridge` 可用。

如果你是在虚拟环境里运行，请先在该虚拟环境中安装 `requirements.txt`。ROS Noetic 会通过 `genpy` 间接导入 `yaml`，如果缺少 `PyYAML`，程序会在订阅 topic 之前就启动失败。

如果你希望在同一个虚拟环境中直接使用 `roslaunch`、`rostopic` 等 ROS 命令行工具，还需要确保 `rospkg` 也已安装。当前 `requirements.txt` 已经包含该依赖。

## HTTP Fast 模式

当前这台机器上已经验证可用的相机话题是：

- `/camera/color/image_raw`
- `/camera/depth/image_raw`
- `/camera/color/camera_info`
- `/camera/depth/camera_info`

如果你的部署环境使用的是 `/usb_cam_color/*`，只需要把对应参数替换掉即可。

```bash
source .venv/bin/activate
source /opt/ros/noetic/setup.bash
source ~/catkin_ws/devel/setup.bash
export ROS_MASTER_URI=http://localhost:11311
unset ROS_HOSTNAME
unset ROS_IP
python3 -m client.main \
  --transport http_fast \
  --server-url http://10.224.36.118:19999 \
  --goal-x 3.0 \
  --goal-y 0.5 \
  --rgb-topic /camera/color/image_raw \
  --depth-topic /camera/depth/image_raw \
  --rgb-info-topic /camera/color/camera_info \
  --depth-info-topic /camera/depth/camera_info \
  --rgb-width 320 \
  --rgb-height 240 \
  --depth-width 320 \
  --depth-height 240 \
  --jpeg-quality 60 \
  --send-fps 5 \
  --request-timeout 5 \
  --show-stats \
  --latest-json latest_result.json \
  --save-json results
```

## ZMQ 模式

```bash
source .venv/bin/activate
source /opt/ros/noetic/setup.bash
source ~/catkin_ws/devel/setup.bash
export ROS_MASTER_URI=http://localhost:11311
unset ROS_HOSTNAME
unset ROS_IP
python3 -m client.main \
  --transport zmq \
  --goal-x 3.0 \
  --goal-y 0.5 \
  --rgb-topic /camera/color/image_raw \
  --depth-topic /camera/depth/image_raw \
  --rgb-info-topic /camera/color/camera_info \
  --depth-info-topic /camera/depth/camera_info \
  --zmq-send-endpoint tcp://10.224.36.118:5555 \
  --zmq-recv-endpoint tcp://10.224.36.118:5556 \
  --show-stats
```

未来的 ZMQ bridge 建议接受以下 msgpack 字段：

- `type`：`reset` 或 `step`
- `frame_id`
- `capture_ts_ms`
- `send_ts_ms`
- `intrinsic`
- `goal_x`
- `goal_y`
- `image_jpeg`
- `depth_png`

## Overlay 视频

可以生成一个带可视化叠加信息的 mp4 视频，内容包括：

- RGB 图像
- top-down 轨迹图
- `frame_id`
- `goal_x` / `goal_y`
- `end_to_end_ms`
- `request_total_ms`
- `transport_overhead_ms`
- `server_total_ms`
- `server_inference_ms`
- `capture` / `resize` / `encode` 耗时

开启方式是在运行客户端时增加：

```bash
--overlay-video overlays/run01.mp4
```

如果希望单独指定视频帧率，还可以增加：

```bash
--overlay-fps 5
```

如果 `--overlay-fps` 不指定或设为 `0`，程序会默认复用 `--send-fps`；如果 `send_fps=0`，则回退到 `5 fps`。

完整示例：

```bash
python3 -m client.main \
  --transport http_fast \
  --server-url http://10.224.36.118:19999 \
  --goal-x 3.0 \
  --goal-y 0.5 \
  --rgb-topic /camera/color/image_raw \
  --depth-topic /camera/depth/image_raw \
  --rgb-info-topic /camera/color/camera_info \
  --depth-info-topic /camera/depth/camera_info \
  --rgb-width 320 \
  --rgb-height 240 \
  --depth-width 320 \
  --depth-height 240 \
  --jpeg-quality 60 \
  --send-fps 5 \
  --overlay-video overlays/run01.mp4 \
  --latest-json latest_result.json
```

注意事项：

- 当前这项能力是“边跑边生成视频”，不是离线从 `results/*.json` 反推生成。
- 仅靠当前保存下来的 JSON 结果，无法恢复 RGB 图像，因此不能直接从现有 JSON 补出完整 overlay 视频。
- 如果你要拿到 overlay 视频，需要在下一次运行客户端时带上 `--overlay-video`。

## 延迟验证

客户端正常运行时，会打印类似下面的日志：

```text
frame=42 transport=http_fast end_to_end_ms=742.18 server_total_ms=610.00 server_inference_ms=582.40 trajectory_points=8
```

如果想看更详细的耗时，请带上 `--show-stats`。重点关注：

- `end_to_end_ms`
- `request_total_ms`
- `server_total_ms`
- 程序退出时打印的 buffer drop 统计

如果优化生效，那么相对于旧的 multipart 客户端，`end_to_end_ms - server_total_ms` 应该明显下降；同时由于缓冲区固定为 1，不应出现旧帧无限堆积。

## 当前实测延迟

下面这些数字来自 2026-03-19 在当前机器上采集到的最近 25 份 HTTP fast 成功结果文件，统计源为 `results/` 目录。

### 指标定义

- `request_total_ms`：客户端从发起 HTTP 请求到收到响应的总往返时间
- `server_total_ms`：服务端上报的总处理时间，包含解析、解码和推理
- `transport_overhead_ms = request_total_ms - server_total_ms`
- `end_to_end_ms`：从采集到收到服务端响应的完整客户端总耗时
- `e2e_minus_server_ms = end_to_end_ms - server_total_ms`
- `local_preprocess_ms = image_load_or_capture_ms + resize_ms + encode_ms`

### 统计表

| 指标 | 平均值 (ms) | P50 (ms) | P90 (ms) | 最小值 (ms) | 最大值 (ms) |
|---|---:|---:|---:|---:|---:|
| `image_load_or_capture_ms` | 1.34 | 1.10 | 2.47 | 0.69 | 3.46 |
| `resize_ms` | 4.36 | 4.51 | 5.60 | 3.20 | 6.41 |
| `encode_ms` | 3.47 | 3.06 | 5.37 | 2.69 | 5.83 |
| `local_preprocess_ms` | 9.18 | 8.69 | 11.72 | 6.68 | 14.89 |
| `request_total_ms` | 905.21 | 727.93 | 1725.25 | 655.95 | 2498.67 |
| `server_inference_ms` | 883.43 | 712.00 | 1597.57 | 639.90 | 2474.96 |
| `server_total_ms` | 889.74 | 713.23 | 1711.03 | 641.38 | 2477.09 |
| `transport_overhead_ms` | 15.47 | 14.93 | 16.98 | 13.77 | 21.58 |
| `end_to_end_ms` | 932.38 | 774.22 | 1770.44 | 666.97 | 2514.86 |
| `e2e_minus_server_ms` | 42.64 | 38.26 | 63.64 | 24.79 | 69.96 |

### 这些数字怎么理解

- 传输链路本身现在已经很小，而且比较稳定。HTTP fast 模式下，往返传输开销大多落在 `14` 到 `17 ms`。
- 如果粗略按上下行对半估算，单向传输大约在 `7` 到 `8 ms`。
- 当前主要瓶颈已经不再是客户端传输，而是服务端推理本体。较轻负载下大约在 `0.64 s` 左右，波动大时还会更高。
- 采集端本地预处理开销也比较小，平均约 `9 ms`，包括采集转换、resize 和编码。

近期较稳定的几帧如下：

- `frame 1125`：request `658.30 ms`，server total `642.88 ms`，transport overhead `15.41 ms`，end-to-end `688.77 ms`
- `frame 1145`：request `657.32 ms`，server total `642.35 ms`，transport overhead `14.97 ms`，end-to-end `700.07 ms`
- `frame 1166`：request `656.87 ms`，server total `642.64 ms`，transport overhead `14.23 ms`，end-to-end `671.27 ms`
- `frame 1186`：request `669.47 ms`，server total `653.92 ms`，transport overhead `15.55 ms`，end-to-end `692.18 ms`
- `frame 1207`：request `655.95 ms`，server total `642.17 ms`，transport overhead `13.77 ms`，end-to-end `666.97 ms`

### 当前可以得出的结论

客户端传输链路已经不再是主瓶颈。启用 HTTP fast 之后，单次请求的纯链路额外开销大约只有 `15 ms` 往返，而服务端推理仍然是几百毫秒量级。也就是说，这个低延迟客户端已经成功把“传输成本”压缩到了端到端预算里较小的一部分。

## 为什么现在会快这么多

这次提速不是靠单一优化，而是多项改造叠加后的结果：

1. 先 resize 再上传

   RGB 和 depth 都在采集端先缩放，再进行网络发送。相比上传更大的原图，传输字节数会显著下降。

2. 先压缩再上传

   RGB 被编码成 JPEG，depth 被编码成 16-bit PNG。网络上传输的是压缩后的数据，而不是原始图像张量。

3. 使用 HTTP fast endpoint 替代 multipart

   fast 模式通过 `application/octet-stream` 直接发送一份 msgpack 二进制 body 到 `/pointgoal_step_fast`。这比 multipart/form-data 少了一层边界解析和表单拆包，客户端和服务端都更轻。

4. latest-frame-only 单槽缓冲

   原始帧和编码帧都使用单槽 latest buffer。新帧到来时直接覆盖旧帧，而不是继续排队，因此不会因为前一帧推理慢而把旧数据一层层堆起来。

5. 采集、编码、发送解耦

   采集线程、编码线程、发送线程拆开后，ROS 回调路径更短，发送线程也可以始终拉取“当前最新”的编码结果。

6. 到发送时刻再取最新帧

   发送线程不是先取帧再等待速率窗口，而是先等到下一次发送时机，再从缓冲区取出最新帧。这样可以避免“拿到一帧后在睡眠期间变旧，醒来却还把旧帧发出去”的问题。

7. 复用 HTTP keep-alive 连接

   客户端使用 `requests.Session` 复用连接，而不是每一帧都重新建连，这进一步减少了请求额外开销。

## HTTP Fast 的优点与潜在问题

HTTP fast 是当前最适合先落地的方案，因为它简单、稳定，而且服务端已经部署好了。但它也有一些 tradeoff：

- 它本质上仍然是请求-响应式 HTTP。当前客户端同一时间只保持一个 in-flight 请求，所以如果服务端卡住，有效发送帧率会一起下降。
- 它仍然要承担 TCP 和 HTTP 的基础 framing 开销。未来如果切到 ZMQ bridge，理论上还能继续缩一点，但从当前实测看，这部分开销已经很小，远小于服务端推理。
- 协议更严格。客户端和服务端必须完全一致地约定 msgpack 字段名与二进制数据语义。
- 如果 depth topic 是浮点深度图，客户端会按 `--depth-u16-scale` 转成 `uint16` 再写 PNG。服务端必须明确 `depth_png` 的单位解释是否一致。
- 当前这台机器的相机流分辨率是 `640x360`，而示例默认压到 `320x240`。虽然内参会同步缩放，但这不是严格保宽高比的 resize，图像会产生一定几何拉伸。如果后续更重视几何一致性，可以考虑改成 `320x180` 或让服务端接受更匹配原始宽高比的输入尺寸。
- 如果链路中间经过反向代理、网关或某些带缓冲的 HTTP 组件，仍可能引入额外缓存延迟。当前实测数据来自直连局域网环境。

## 为什么会生成很多 JSON 文件

如果运行时同时带了：

- `--save-json results`
- `--latest-json latest_result.json`

那么每一次成功推理返回都会保存一份 `results/frame_*.json`，同时最新一份结果也会覆盖写入 `latest_result.json`。

这属于预期行为，方便调试和离线分析。但在 `--send-fps 5` 下，文件数量会很快增长。如果想更偏向生产模式，可以去掉 `--save-json`，只保留 `--latest-json latest_result.json`。

## 说明

- Depth 始终按单通道 16-bit PNG 编码。
- 对于浮点深度图，客户端会按 `--depth-u16-scale` 转成 `uint16`，默认是米转毫米。
- `navigator_reset` 只会在拿到第一帧有效同步图像并计算出缩放后的 intrinsic 后发送一次。
