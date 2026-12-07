import asyncio
import logging
import os

from aiohttp import web
import discord
from discord import app_commands
from discord.ext import commands

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("ticket-cleaner")

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN", "")
PORT = int(os.getenv("PORT", "10000"))

intents = discord.Intents.default()
intents.guilds = True

bot = commands.Bot(command_prefix="!", intents=intents)


async def health_handler(request: web.Request) -> web.Response:
    return web.Response(text="OK", status=200)


async def start_health_server() -> None:
    app = web.Application()
    app.router.add_get("/", health_handler)
    app.router.add_get("/health", health_handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, host="0.0.0.0", port=PORT)
    await site.start()
    logger.info("Health server listening on port %s", PORT)


@bot.event
async def on_ready() -> None:
    await bot.tree.sync()
    logger.info("Logged in as %s (ID: %s)", bot.user, bot.user.id)


def collect_matching_channels(
    guild: discord.Guild,
    prefix: str,
    category: discord.CategoryChannel | None,
    include_threads: bool,
) -> list[discord.abc.GuildChannel | discord.Thread]:
    normalized_prefix = prefix.lower().strip()
    targets: list[discord.abc.GuildChannel | discord.Thread] = []

    for channel in guild.text_channels:
        if category is not None and channel.category_id != category.id:
            continue
        if normalized_prefix and not channel.name.lower().startswith(normalized_prefix):
            continue
        targets.append(channel)

        if include_threads:
            for thread in channel.threads:
                if normalized_prefix and not thread.name.lower().startswith(normalized_prefix):
                    continue
                targets.append(thread)

    if include_threads:
        for thread in guild.threads:
            if thread not in targets:
                parent_cat_id = getattr(thread.parent, "category_id", None)
                if category is not None and parent_cat_id != category.id:
                    continue
                if normalized_prefix and not thread.name.lower().startswith(normalized_prefix):
                    continue
                targets.append(thread)

    return targets


@bot.tree.command(
    name="xoa_ticket",
    description="Xóa hàng loạt hoặc xóa theo số lượng các kênh/thread ticket khớp điều kiện",
)
@app_commands.describe(
    prefix="Tiền tố tên ticket cần xóa (mặc định: ticket-). Để trống nếu lọc theo category",
    so_luong="Số lượng ticket tối đa muốn xóa (bỏ trống hoặc 0 để xóa tất cả ticket khớp)",
    category="Chỉ xóa ticket nằm trong Category này (tùy chọn)",
    bao_gom_thread="Có xóa cả Thread khớp tên hay không (mặc định: False)",
    xem_truoc="True = chỉ liệt kê, chưa xóa thật (mặc định: True để an toàn)",
)
@app_commands.default_permissions(manage_channels=True)
async def xoa_ticket(
    interaction: discord.Interaction,
    prefix: str = "ticket-",
    so_luong: app_commands.Range[int, 0, 500] = 0,
    category: discord.CategoryChannel | None = None,
    bao_gom_thread: bool = False,
    xem_truoc: bool = True,
) -> None:
    if interaction.guild is None:
        await interaction.response.send_message(
            "Lệnh này chỉ dùng được trong Server.", ephemeral=True
        )
        return

    if not interaction.user.guild_permissions.manage_channels:
        await interaction.response.send_message(
            "Bạn cần quyền **Manage Channels** để dùng lệnh này.", ephemeral=True
        )
        return

    await interaction.response.defer(ephemeral=True, thinking=True)

    matched = collect_matching_channels(
        guild=interaction.guild,
        prefix=prefix,
        category=category,
        include_threads=bao_gom_thread,
    )

    # Sắp xếp cũ nhất lên trước để xóa có thứ tự
    matched.sort(key=lambda item: item.created_at or discord.utils.utcnow())

    if so_luong > 0:
        selected = matched[:so_luong]
    else:
        selected = matched

    if not selected:
        await interaction.followup.send(
            "Không tìm thấy ticket nào khớp với điều kiện lọc.", ephemeral=True
        )
        return

    preview_names = ", ".join(f"`#{ch.name}`" for ch in selected[:15])
    more_text = f" ... và {len(selected) - 15} mục khác" if len(selected) > 15 else ""

    if xem_truoc:
        await interaction.followup.send(
            f"**[XEM TRƯỚC]** Tìm thấy **{len(matched)}** mục khớp, sẽ xóa **{len(selected)}** mục:\n"
            f"{preview_names}{more_text}\n\n"
            f"Chạy lại với `xem_truoc: False` để thực hiện xóa thật.",
            ephemeral=True,
        )
        return

    deleted_count = 0
    failed_items: list[str] = []

    for item in selected:
        try:
            await item.delete(reason=f"Bulk ticket cleanup by {interaction.user} ({interaction.user.id})")
            deleted_count += 1
            # Nghỉ nhẹ để giảm áp lực rate limit khi xóa số lượng lớn
            await asyncio.sleep(0.6)
        except discord.Forbidden:
            failed_items.append(f"`#{item.name}` (thiếu quyền)")
        except discord.HTTPException as exc:
            failed_items.append(f"`#{item.name}` (HTTP {exc.status})")
        except Exception as exc:
            failed_items.append(f"`#{item.name}` ({exc})")

    summary = (
        f"Hoàn tất: Đã xóa **{deleted_count}/{len(selected)}** ticket "
        f"(tổng khớp ban đầu: **{len(matched)}**)."
    )
    if failed_items:
        fail_preview = ", ".join(failed_items[:10])
        summary += f"\nLỗi ({len(failed_items)}): {fail_preview}"

    await interaction.followup.send(summary, ephemeral=True)


async def main() -> None:
    if not DISCORD_TOKEN:
        raise RuntimeError("Thiếu biến môi trường DISCORD_TOKEN.")

    await start_health_server()
    async with bot:
        await bot.start(DISCORD_TOKEN)


if __name__ == "__main__":
    asyncio.run(main())
