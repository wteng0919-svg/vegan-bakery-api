"""extend catalog media and storefront settings

Revision ID: 3b436b8d3449
Revises: 65304c0b00c3
Create Date: 2026-12-27 18:45:32.851805

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '3b436b8d3449'
down_revision: Union[str, None] = '65304c0b00c3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CANCEL_POLICY_FULL = (
    "待支付订单可随时取消，不产生任何扣款；演示支付成功后订单进入备货与制作排期，"
    "暂不支持在线取消或退款；如遇问题，请在正式营业场景下联系门店处理。"
    "本页面所有支付与退款均为前端模拟，不会真实扣款。"
)
CANCEL_POLICY_SHORT = (
    "提交订单后会为你预占所选时段与库存，请在预占到期前完成支付；"
    "超时未支付将自动取消并释放预占名额与库存。"
)


def upgrade() -> None:
    op.create_table(
        'product_images',
        sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column('product_id', sa.String(length=64), nullable=False),
        sa.Column('file_path', sa.String(length=255), nullable=False),
        sa.Column('alt_text', sa.String(length=255), nullable=False),
        sa.Column('sort_order', sa.Integer(), nullable=False),
        sa.Column('is_primary', sa.Boolean(), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False),
        sa.Column('content_type', sa.String(length=64), nullable=False),
        sa.Column('width', sa.Integer(), nullable=False),
        sa.Column('height', sa.Integer(), nullable=False),
        sa.Column('size_bytes', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.CheckConstraint('sort_order >= 0', name='ck_product_images_sort_order'),
        sa.CheckConstraint('width >= 0 AND height >= 0 AND size_bytes >= 0', name='ck_product_images_meta'),
        sa.ForeignKeyConstraint(['product_id'], ['products.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('file_path'),
    )
    op.create_index(
        'ix_product_images_product_active_sort',
        'product_images',
        ['product_id', 'is_active', 'sort_order'],
        unique=False,
    )

    # 已有数据表新增 NOT NULL 列时先带临时默认值，回填后再去掉默认值
    op.add_column(
        'customization_options',
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.text('1')),
    )
    op.alter_column('customization_options', 'is_active', server_default=None)

    op.add_column(
        'order_lines',
        sa.Column('image_url', sa.String(length=512), nullable=True),
    )

    op.add_column(
        'stores',
        sa.Column('closed_note', sa.String(length=255), nullable=False, server_default=''),
    )
    op.alter_column('stores', 'closed_note', server_default=None)

    bind = op.get_bind()
    # 保留现有演示门店文案（仅当字段为空时回填，不覆盖已存在配置）
    bind.execute(
        sa.text(
            "UPDATE stores SET closed_note = :note "
            "WHERE id = 'xian-demo-store' AND closed_note = ''"
        ),
        {"note": "每周一店休（演示）"},
    )
    # 公共结算配置依赖的取消说明设置：缺失时写入与现有演示一致的默认值
    for key, value in (
        ("cancel_policy_full", CANCEL_POLICY_FULL),
        ("cancel_policy_short", CANCEL_POLICY_SHORT),
    ):
        exists = bind.execute(
            sa.text("SELECT 1 FROM app_settings WHERE `key` = :key"), {"key": key}
        ).first()
        if exists is None:
            bind.execute(
                sa.text(
                    "INSERT INTO app_settings (`key`, `value`, `updated_at`) "
                    "VALUES (:key, :value, UTC_TIMESTAMP())"
                ),
                {"key": key, "value": value},
            )


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(sa.text("DELETE FROM app_settings WHERE `key` = 'cancel_policy_short'"))
    op.drop_column('stores', 'closed_note')
    op.drop_column('order_lines', 'image_url')
    op.drop_column('customization_options', 'is_active')
    op.drop_index('ix_product_images_product_active_sort', table_name='product_images')
    op.drop_table('product_images')
