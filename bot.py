import asyncio
import datetime
import logging
import os

from aiohttp import web
import discord
from discord.ext import commands, tasks

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("ticket-cleaner")

# ================= CẤU HÌNH QUA BIẾN MÔI TRƯỜNG (ENV) =================
TOKEN = os.getenv("DISCORD_TOKEN", "").strip()
REQUIRED_ROLE_NAME = os.getenv("OWNER_ROLE_NAME", "Owner").strip()

TARGET_CATEGORY_ID = int(os.getenv("TICKET_CATEGORY_ID", "0") or "0")
TICKET_PREFIX = os.getenv("TICKET_PREFIX", "ticket-").lower()
ONLY_IF_CONTAINS = os.getenv("ONLY_IF_CONTAINS", "").lower()
IDLE_HOURS = float(os.getenv("IDLE_HOURS", "24") or "24")
CHECK_INTERVAL_MINUTES = int(os.getenv("CHECK_INTERVAL_MINUTES", "15") or "15")
DRY_RUN = os.getenv("DRY_RUN", "false").lower() == "true"

if not TOKEN:
    raise RuntimeError("Thiếu biến môi trường DISCORD_TOKEN!")

intents = discord.Intents.default()
intents.guilds = True
intents.messages = True
intents.message_content = True  # Bắt buộc để nhận lệnh prefix "/"

bot = commands.Bot(command_prefix="/", intents=intents, help_command=None)


# ================= KIỂM TRA QUYỀN ROLE "Owner" =================
def is_owner_role():
    async def predicate(ctx: commands.Context) -> bool:
        if ctx.guild is None or not isinstance(ctx.author, discord.Member):
            return False
        has_role = any(
            role.name.lower() == REQUIRED_ROLE_NAME.lower()
            for role in ctx.author.roles
        )
        if not has_role:
            raise commands.MissingRole(REQUIRED_ROLE_NAME)
        return True

    return commands.check(predicate)


@bot.event
async def on_command_error(ctx: commands.Context, error: commands.CommandError):
    if isinstance(error, commands.CommandNotFound):
        return  # Bỏ qua nếu người dùng gõ "/" cho bot khác
    if isinstance(error, (commands.MissingRole, commands.CheckFailure)):
        await ctx.reply(
            f"⛔ Chỉ thành viên có role **{REQUIRED_ROLE_NAME}** mới được dùng bot này.",
            delete_after=8,
        )
        return
    if isinstance(error, commands.BadArgument):
        await ctx.reply("❌ Tham số không hợp lệ.", delete_after=8)
        return
    logger.error("Lỗi lệnh %s: %s", ctx.command, error)


# ================= LOGIC LỌC & XÓA TICKET =================
def is_ticket_channel(channel: discord.abc.GuildChannel) -> bool:
    if not isinstance(channel, discord.TextChannel):
        return False
    if TARGET_CATEGORY_ID and channel.category_id != TARGET_CATEGORY_ID:
        return False
    name = channel.name.lower()
    if TICKET_PREFIX and not name.startswith(TICKET_PREFIX):
        return False
    if ONLY_IF_CONTAINS and ONLY_IF_CONTAINS not in name:
        return False
    return True


async def get_last_activity_utc(channel: discord.TextChannel) -> datetime.datetime:
    if channel.last_message_id:
        try:
            msg = await channel.fetch_message(channel.last_message_id)
            return msg.created_at.astimezone(datetime.timezone.utc)
        except discord.NotFound:
            pass
        except discord.HTTPException:
            pass

    try:
        async for msg in channel.history(limit=1):
            return msg.created_at.astimezone(datetime.timezone.utc)
    except discord.HTTPException:
        pass

    return channel.created_at.astimezone(datetime.timezone.utc)


async def run_cleanup(guild: discord.Guild, force_all: bool = False) -> tuple[int, int]:
    """Trả về (số kênh đã xóa, số kênh lỗi). force_all=True sẽ bỏ qua thời gian idle."""
    now = datetime.datetime.now(datetime.timezone.utc)
    threshold = datetime.timedelta(hours=IDLE_HOURS)
    deleted = 0
    failed = 0

    for channel in list(guild.text_channels):
        if not is_ticket_channel(channel):
            continue

        if not force_all:
            last_active = await get_last_activity_utc(channel)
            if (now - last_active) < threshold:
                continue

        if DRY_RUN:
            logger.info("[DRY_RUN] Sẽ xóa #%s (%s)", channel.name, guild.name)
            deleted += 1
            continue

        try:
            await channel.delete(reason="Dọn ticket tự động / lệnh từ Owner")
            deleted += 1
            await asyncio.sleep(1.2)
        except discord.HTTPException as exc:
            logger.error("Không thể xóa #%s: %s", channel.name, exc)
            failed += 1

    return deleted, failed


@tasks.loop(minutes=CHECK_INTERVAL_MINUTES)
async def auto_delete_tickets():
    for guild in bot.guilds:
        deleted, failed = await run_cleanup(guild, force_all=False)
        if deleted or failed:
            logger.info(
                "[Auto] Guild %s: đã xóa %d ticket, lỗi %d",
                guild.name,
                deleted,
                failed,
            )


@auto_delete_tickets.before_loop
async def before_auto_delete():
    await bot.wait_until_ready()
    logger.info("Bot %s đã sẵn sàng với prefix '/' (Role yêu cầu: %s)", bot.user, REQUIRED_ROLE_NAME)


# ================= CÁC LỆNH PREFIX "/" CHO ROLE OWNER =================
@bot.command(name="help")
@is_owner_role()
async def help_cmd(ctx: commands.Context):
    msg = (
        f"**Danh sách lệnh Ticket Cleaner (chỉ role `{REQUIRED_ROLE_NAME}`):**\n"
        f"• `/status` — Xem cấu hình & số ticket hiện tại\n"
        f"• `/cleantickets` — Quét và xóa ngay các ticket quá hạn `{IDLE_HOURS}h`\n"
        f"• `/purgealltickets` — Xóa **TẤT CẢ** kênh ticket ngay lập tức (không chờ idle)\n"
        f"• `/delticket` — Xóa ngay kênh ticket hiện tại đang gõ lệnh\n"
        f"• `/setidle <giờ>` — Đổi số giờ không hoạt động trước khi tự xóa (VD: `/setidle 12`)\n"
        f"• `/toggleauto` — Bật/tắt chế độ tự động quét 24/7"
    )
    await ctx.reply(msg)


@bot.command(name="status")
@is_owner_role()
async def status_cmd(ctx: commands.Context):
    tickets = [c for c in ctx.guild.text_channels if is_ticket_channel(c)]
    state = "ĐANG BẬT" if auto_delete_tickets.is_running() else "ĐANG TẮT"
    await ctx.reply(
        f"**Trạng thái Ticket Cleaner:**\n"
        f"• Tự động quét: **{state}** (mỗi `{CHECK_INTERVAL_MINUTES}` phút)\n"
        f"• Thời gian idle tự xóa: **`{IDLE_HOURS}` giờ**\n"
        f"• Prefix kênh: `{TICKET_PREFIX}` | Category ID: `{TARGET_CATEGORY_ID or 'Tất cả'}`\n"
        f"• Số kênh ticket khớp điều kiện hiện tại: **{len(tickets)}**\n"
        f"• Dry-run: `{DRY_RUN}`"
    )


@bot.command(name="cleantickets")
@is_owner_role()
async def clean_tickets_cmd(ctx: commands.Context):
    status_msg = await ctx.reply("⏳ Đang quét các ticket quá hạn...")
    deleted, failed = await run_cleanup(ctx.guild, force_all=False)
    await status_msg.edit(
        content=f"✅ Hoàn tất! Đã xóa **{deleted}** ticket quá hạn (lỗi: **{failed}**)."
    )


@bot.command(name="purgealltickets")
@is_owner_role()
async def purge_all_tickets_cmd(ctx: commands.Context):
    tickets = [c for c in ctx.guild.text_channels if is_ticket_channel(c)]
    if not tickets:
        await ctx.reply("Không tìm thấy kênh ticket nào khớp cấu hình.")
        return

    await ctx.reply(f"⚠️ Đang xóa toàn bộ **{len(tickets)}** kênh ticket...")
    deleted, failed = await run_cleanup(ctx.guild, force_all=True)
    # Nếu kênh gọi lệnh không phải ticket thì gửi thông báo kết quả
    if not is_ticket_channel(ctx.channel):
        await ctx.send(f"✅ Đã xóa **{deleted}** ticket (lỗi: **{failed}**).")


@bot.command(name="delticket")
@is_owner_role()
async def delete_current_ticket_cmd(ctx: commands.Context):
    if not is_ticket_channel(ctx.channel):
        await ctx.reply("❌ Kênh này không khớp điều kiện là kênh ticket.", delete_after=6)
        return
    await ctx.send("🗑️ Đang xóa kênh ticket này...")
    await asyncio.sleep(1)
    await ctx.channel.delete(reason=f"Xóa thủ công bởi {ctx.author}")


@bot.command(name="setidle")
@is_owner_role()
async def set_idle_cmd(ctx: commands.Context, hours: float):
    global IDLE_HOURS
    if hours <= 0:
        await ctx.reply("❌ Số giờ phải lớn hơn 0.")
        return
    IDLE_HOURS = hours
    await ctx.reply(f"✅ Đã cập nhật thời gian tự xóa ticket không hoạt động thành **{IDLE_HOURS} giờ**.")


@bot.command(name="toggleauto")
@is_owner_role()
async def toggle_auto_cmd(ctx: commands.Context):
    if auto_delete_tickets.is_running():
        auto_delete_tickets.cancel()
        await ctx.reply("⏸️ Đã **TẮT** tự động quét xóa ticket.")
    else:
        auto_delete_tickets.start()
        await ctx.reply("▶️ Đã **BẬT** tự động quét xóa ticket.")


# ================= WEB SERVER GIỮ PORT CHO RENDER =================
async def health_check(request: web.Request) -> web.Response:
    return web.Response(text="OK - Ticket Auto Cleaner Running")


async def start_web_server() -> web.AppRunner:
    app = web.Application()
    app.router.add_get("/", health_check)
    app.router.add_get("/health", health_check)

    runner = web.AppRunner(app)
    await runner.setup()

    port = int(os.getenv("PORT", "10000"))
    site = web.TCPSite(runner, host="0.0.0.0", port=port)
    await site.start()
    return runner


async def main():
    runner = await start_web_server()
    try:
        async with bot:
            auto_delete_tickets.start()
            await bot.start(TOKEN)
    finally:
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
