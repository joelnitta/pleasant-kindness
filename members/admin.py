from django.contrib import admin

from .models import Member, MemberEmail


class MemberEmailInline(admin.TabularInline):
    model = MemberEmail
    extra = 1


@admin.register(Member)
class MemberAdmin(admin.ModelAdmin):
    list_display = [
        'last_name', 'first_name', 'institution', 'country',
        'has_account', 'is_active',
    ]
    list_display_links = ['last_name', 'first_name']
    list_filter = [
        'is_active', ('user', admin.EmptyFieldListFilter), 'country',
    ]
    search_fields = ['first_name', 'last_name', 'emails__email', 'orcid', 'github_username']
    autocomplete_fields = ['user']
    readonly_fields = [
        'verified_orcid', 'verified_github_username', 'details_edited_at',
    ]
    inlines = [MemberEmailInline]

    @admin.display(boolean=True, description='account')
    def has_account(self, member):
        return member.user_id is not None
