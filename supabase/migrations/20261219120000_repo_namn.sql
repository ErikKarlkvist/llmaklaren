-- Repot heter llmaklaren sedan 2026-12-19 (förut montyolose). Klockan anropar GitHubs API med repots namn, och
-- pg_net följer inte GitHubs omdirigering från det gamla namnet, så funktionen pekas om här. Jobben i pg_cron
-- anropar funktionen och behöver inte ändras.
do $outer$
begin
    if not exists (select 1 from pg_available_extensions where name = 'pg_cron')
       or not exists (select 1 from pg_available_extensions where name = 'pg_net') then
        raise notice 'pg_cron eller pg_net saknas (lokal testdatabas): hoppar över schemat';
        return;
    end if;
    execute $f$
        create or replace function stockbot_dispatch(mode text) returns void
        language plpgsql security definer set search_path = public as $body$
        declare
            token text;
        begin
            select decrypted_secret into token from vault.decrypted_secrets where name = 'github_dispatch_token';
            if token is null then
                return;
            end if;
            perform net.http_post(
                url := 'https://api.github.com/repos/ErikKarlkvist/llmaklaren/actions/workflows/tick.yml/dispatches',
                headers := jsonb_build_object('Authorization', 'Bearer ' || token, 'Accept', 'application/vnd.github+json',
                                              'X-GitHub-Api-Version', '2022-11-28', 'User-Agent', 'stockbot',
                                              'Content-Type', 'application/json'),
                body := jsonb_build_object('ref', 'main', 'inputs', jsonb_build_object('mode', mode)));
        end $body$;
    $f$;
    execute 'revoke all on function stockbot_dispatch(text) from public, anon, authenticated';
end $outer$;
