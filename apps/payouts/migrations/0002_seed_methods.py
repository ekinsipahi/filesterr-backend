"""Starter payout methods (owner can edit, add or switch them off in the admin: Payouts → Payout methods).
No fee or extra minimum is set: the plan minimum ($5 Free, $2 paid) applies, as the site says."""
from django.db import migrations

METHODS = [
    dict(code='paypal', label='PayPal', account_format='email', account_placeholder='you@example.com',
         description='The email address of your PayPal account.', sort_order=10),
    dict(code='usdt_trc20', label='USDT (TRC-20)', account_format='wallet', account_prefix='T',
         account_placeholder='T…', description='Your USDT wallet address on the TRON network (starts with T).',
         sort_order=20),
    dict(code='binance_pay', label='Binance Pay', account_format='text', account_placeholder='Binance Pay ID or email',
         description='Your Binance Pay ID, or the email of your Binance account.', sort_order=30),
]


def seed(apps, schema_editor):
    PayoutMethod = apps.get_model('payouts', 'PayoutMethod')
    for m in METHODS:
        PayoutMethod.objects.get_or_create(code=m['code'], defaults=m)


def unseed(apps, schema_editor):
    apps.get_model('payouts', 'PayoutMethod').objects.filter(code__in=[m['code'] for m in METHODS]).delete()


class Migration(migrations.Migration):
    dependencies = [('payouts', '0001_initial')]
    operations = [migrations.RunPython(seed, unseed)]
