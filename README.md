# Xiaohongshu (RedNote) Downloader

Download Xiaohongshu / RedNote notes with their full-size images or video, text and counts. Export search results, comments and creator posts to CSV. No Xiaohongshu account, no cookie, no browser.

[**Get an API key**](https://everyinfra.com/app?utm_source=github&utm_medium=tool_repo&utm_campaign=xiaohongshu-downloader&utm_content=en_top_key#keys) · [中文](#中文) · [Prices and trial credit](https://everyinfra.com/en/pricing?utm_source=github&utm_medium=tool_repo&utm_campaign=xiaohongshu-downloader&utm_content=en_top_pricing)

```bash
pipx install git+https://github.com/everyinfra/xiaohongshu-downloader
export EVERYINFRA_API_KEY=<your API key>
xhs-dl download https://www.xiaohongshu.com/explore/6b08f520000000002a01ebb4
```

![xhs-dl saves a 16-image note, then a 28-minute video](docs/demo.gif)

<sub>Output of real runs, with the waiting time cut. One note usually takes 10 to 40 seconds.</sub>

## What you can do

| Command | What you get | Calls |
|---|---|---|
| `xhs-dl download LINK...` | A folder per note: every image in order or `video.mp4`, plus `note.json` | 1 per image note, 2 per video note |
| `xhs-dl search KEYWORD --pages 3 --csv out.csv` | Notes with title, text, likes, saves, comments, author and link | 1 per page, up to 20 notes |
| `xhs-dl comments LINK --pages 5 --csv out.csv` | Comments with likes, time, region and author | 1 per page, up to 15 comments |
| `xhs-dl user PROFILE_LINK --pages 2 --csv out.csv` | A creator's notes, with the follower count printed first | 1, plus 1 per page of about 20 notes |

One call costs $0.0056 ($5.56 per 1,000). Every command prints how many calls it made and what they cost.

- `search` and `user` also take `--download` to save every note they find.
- `--json out.json` writes the rows as JSON. CSV files open in Excel without garbled Chinese.
- `search --sort` takes `relevance`, `newest` or `most_liked`.

## Many notes at once

Put one link per line in a file:

```bash
xhs-dl download -i links.txt -o camping --workers 4
```

- Notes that are already saved are skipped without a call, so you can stop and run the same command again. A half-finished video continues where it stopped.
- Notes that fail are listed in `camping/failed.txt` with the reason. Run them again with `xhs-dl download -i camping/failed.txt -o camping`.
- Links can be `/explore/` links, `/discovery/item/` links, share short links or note IDs. Keep the parameters after `?` when a link has them.

## JPG copies

Xiaohongshu images come as JPG, HEIF or WebP. Files are saved as they arrive. To get a JPG copy of the HEIF and WebP ones, install the extra and add `--jpg`:

```bash
pipx install --force "xiaohongshu-downloader[jpg] @ git+https://github.com/everyinfra/xiaohongshu-downloader"
xhs-dl download LINK --jpg
```

## What is in note.json

Title, full text, likes, saves, comments, shares, publish time, region, author, tags, whether it is a brand cooperation note, and the list of saved files. All fields are in the [Xiaohongshu API reference](https://everyinfra.com/en/xiaohongshu-api?utm_source=github&utm_medium=tool_repo&utm_campaign=xiaohongshu-downloader&utm_content=en_fields).

## Good to know

- This tool is a client. Reading Xiaohongshu happens on EveryInfra's servers, which is why you need an API key and not a login.
- Failed calls are not charged. A note that was deleted or is private, and a note with no comments, are valid answers and do count as a call.
- It reads public notes only. Check that you have the right to reuse what you download.
- Python 3.9 or later. No other packages are needed unless you use `--jpg`.

## 中文

小红书笔记下载和采集：给链接存大图、视频和正文，给关键词或博主批量导出 CSV。不用小红书账号、不用 Cookie、不开浏览器。

[**获取 API Key**](https://everyinfra.com/app?utm_source=github&utm_medium=tool_repo&utm_campaign=xiaohongshu-downloader&utm_content=zh_top_key#keys) · [价格和试用额度](https://everyinfra.com/pricing?utm_source=github&utm_medium=tool_repo&utm_campaign=xiaohongshu-downloader&utm_content=zh_top_pricing)

```bash
pipx install git+https://github.com/everyinfra/xiaohongshu-downloader
export EVERYINFRA_API_KEY=<你的 API Key>
xhs-dl download https://www.xiaohongshu.com/explore/6b08f520000000002a01ebb4
```

| 命令 | 得到什么 | 调用次数 |
|---|---|---|
| `xhs-dl download 链接...` | 每条笔记一个文件夹：按顺序的全部图片或 `video.mp4`，加一份 `note.json` | 图文 1 次，视频 2 次 |
| `xhs-dl search 关键词 --pages 3 --csv out.csv` | 笔记标题、正文、点赞、收藏、评论数、作者和链接 | 每页 1 次，一页最多 20 条 |
| `xhs-dl comments 链接 --pages 5 --csv out.csv` | 评论内容、点赞、时间、属地和作者 | 每页 1 次，一页最多 15 条 |
| `xhs-dl user 主页链接 --pages 2 --csv out.csv` | 博主的笔记列表，先打印粉丝数 | 1 次，加每页 1 次，一页约 20 条 |

每次调用 $0.0056（每千次 $5.56）。命令结束时会打印这次调了几次、花了多少。

- `search` 和 `user` 加 `--download`，会把列表里的笔记全部下载下来。搜索结果里的正文可能是截断的，完整正文在下载后的 `note.json` 里。
- 批量下载：把链接一行一条写进 `links.txt`，运行 `xhs-dl download -i links.txt -o camping`。默认同时下 4 条。
- 中断了就重跑同一条命令。下完的会跳过，不再调用；没下完的视频接着下。
- 没下成的写在 `failed.txt`，带原因，运行 `xhs-dl download -i camping/failed.txt -o camping` 重试。
- 小红书的图片有 JPG、HEIF、WebP 三种格式，按原样保存。要把 HEIF 和 WebP 另存一份 JPG，先装 `pipx install --force "xiaohongshu-downloader[jpg] @ git+https://github.com/everyinfra/xiaohongshu-downloader"`，再加 `--jpg`。
- 一条笔记通常要等 10 到 40 秒。
- 调用失败不扣费。笔记已删除或不公开、笔记没有评论，属于查到了结果，照常计一次。
- 只能读公开笔记。下载的内容怎么用，请先确认你有权使用。

全部字段和参数见[小红书 API 文档](https://everyinfra.com/xiaohongshu-api?utm_source=github&utm_medium=tool_repo&utm_campaign=xiaohongshu-downloader&utm_content=zh_fields)。

## License

[MIT](LICENSE)
