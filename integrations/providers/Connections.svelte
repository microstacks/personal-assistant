<!-- Copyright 2026 Infranet Technologies, PBC -->
<script lang="ts">
	import { onDestroy, onMount } from 'svelte';
	import { toast } from 'svelte-sonner';
	import { getModels } from '$lib/apis';
	import { WEBUI_API_BASE_URL } from '$lib/constants';
	import { models } from '$lib/stores';
	import ArrowPath from '$lib/components/icons/ArrowPath.svelte';
	import Plus from '$lib/components/icons/Plus.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';

	type Provider = {
		id: string;
		name: string;
		device: boolean;
		models: number;
		status: 'ready' | 'needs-attention' | 'disconnected';
	};
	type Flow = {
		id: string;
		state: 'pending' | 'connected' | 'failed' | 'cancelled';
		challenge?: { url: string; code: string; expiresInMinutes?: number };
	};

	const base = `${WEBUI_API_BASE_URL}/assistant`;
	const signInLabels: Record<string, string> = { openai: 'Sign in with ChatGPT', xai: 'Sign in with Grok' };
	const statuses = { ready: 'Connected', 'needs-attention': 'Check connection', disconnected: 'Not connected' };
	let providers: Provider[] = [];
	let selected = '';
	let pendingDisconnect = '';
	let key = '';
	let busy = false;
	let loading = true;
	let error = '';
	let flow: Flow | undefined;
	let timer: ReturnType<typeof setTimeout> | undefined;
	let disposed = false;
	$: currentFlow = flow;

	async function request(path: string, method = 'GET', data?: Record<string, string>) {
		const response = await fetch(base + path, {
			method,
			cache: 'no-store',
			headers: {
				Authorization: `Bearer ${localStorage.token}`,
				...(data ? { 'Content-Type': 'application/json' } : {})
			},
			body: data ? JSON.stringify(data) : undefined
		});
		if (!response.ok) {
			const body = await response.json().catch(() => ({}));
			throw new Error(typeof body.detail === 'string' ? body.detail : 'Could not update the provider connection.');
		}
		return response.json();
	}

	async function run(fn: () => Promise<void>) {
		busy = true;
		error = '';
		try {
			await fn();
		} catch (err) {
			error = err instanceof Error ? err.message : 'Could not reach OpenClaw.';
		} finally {
			busy = false;
			loading = false;
		}
	}

	async function refresh(discover = false) {
		providers = await request(discover ? '/refresh' : '/providers', discover ? 'POST' : 'GET');
		await models.set(await getModels(localStorage.token, false, true));
	}

	function select(id: string) {
		key = '';
		error = '';
		pendingDisconnect = '';
		selected = selected === id ? '' : id;
	}

	async function poll(id: string) {
		if (disposed || flow?.id !== id) return;
		try {
			const result: Flow = await request(`/device/${id}`);
			if (disposed || flow?.id !== id) return;
			flow = result;
			if (result.state === 'pending') {
				timer = setTimeout(() => void poll(id), 1500);
			} else if (result.state === 'connected') {
				selected = '';
				toast.success('Provider connected');
				await run(() => refresh());
			} else if (result.state === 'failed') {
				error = 'Device sign-in did not complete. Start again or use an API key.';
			}
		} catch (err) {
			if (flow?.id === id) {
				flow = undefined;
				error = err instanceof Error ? err.message : 'Could not check sign-in.';
			}
		}
	}

	function start(id: string) {
		void run(async () => {
			flow = await request(`/providers/${id}/device`, 'POST');
			if (flow) void poll(flow.id);
		});
	}

	function cancel() {
		const id = flow?.id;
		clearTimeout(timer);
		flow = undefined;
		if (id) void run(async () => { await request(`/device/${id}`, 'DELETE'); });
	}

	function save(id: string) {
		const submitted = key.trim();
		if (!submitted) return;
		key = '';
		void run(async () => {
			await request(`/providers/${id}`, 'PUT', { key: submitted });
			selected = '';
			toast.success('Provider key saved');
			await refresh();
		});
	}

	function disconnect(id: string) {
		void run(async () => {
			await request(`/providers/${id}`, 'DELETE');
			pendingDisconnect = '';
			selected = '';
			await refresh();
		});
	}

	onMount(() => { void run(() => refresh()); });
	onDestroy(() => {
		disposed = true;
		clearTimeout(timer);
		if (flow?.state === 'pending') void request(`/device/${flow.id}`, 'DELETE').catch(() => {});
	});
</script>

<section class="flex w-full flex-col gap-4 text-sm" aria-label="Model providers">
	<div class="flex items-center justify-between gap-3">
		<h2 class="text-base font-semibold">Model providers</h2>
		<button type="button" class="rounded-md p-2 hover:bg-gray-100 dark:hover:bg-gray-800"
			aria-label="Refresh models" title="Refresh models" disabled={busy || currentFlow?.state === 'pending'}
			on:click={() => void run(() => refresh(true))}>
			<ArrowPath className="size-4" />
		</button>
	</div>
	{#if error}<p role="alert" class="text-red-700 dark:text-red-400">{error}</p>{/if}
	{#if loading}<div role="status" aria-label="Loading providers"><Spinner className="size-4" /></div>{/if}
	<div class="divide-y divide-gray-100 dark:divide-gray-800">
		{#each providers as provider (provider.id)}
			<div class="py-3">
				<div class="flex flex-wrap items-center justify-between gap-3">
					<div class="min-w-0">
						<div class="font-medium">{provider.name}</div>
						<div class="text-xs text-gray-500 dark:text-gray-400">
							{statuses[provider.status]}{provider.models ? ` · ${provider.models} ${provider.models === 1 ? 'model' : 'models'}` : ''}
						</div>
					</div>
					<button type="button" class="flex items-center gap-1 rounded-md border border-gray-200 px-3 py-1.5 dark:border-gray-700"
						aria-expanded={selected === provider.id} disabled={busy || currentFlow?.state === 'pending'}
						on:click={() => select(provider.id)}>
						{#if provider.status === 'disconnected'}<Plus className="size-3.5" /> Connect{:else}Manage{/if}
					</button>
				</div>
				{#if selected === provider.id}
					<div class="mt-3 flex flex-col gap-3">
						{#if currentFlow?.state === 'pending'}
							<div aria-live="polite" class="flex flex-wrap items-center gap-3">
								{#if currentFlow.challenge}
									<span>Verification code: <strong class="font-mono">{currentFlow.challenge.code}</strong></span>
									<a class="underline" href={currentFlow.challenge.url} target="_blank" rel="noreferrer noopener">Open provider sign-in</a>
								{:else}<span role="status">Waiting for a verification code…</span>{/if}
								<button type="button" class="rounded-md px-2 py-1.5" on:click={cancel}>Cancel</button>
							</div>
						{:else if pendingDisconnect === provider.id}
							<div class="flex flex-wrap items-center gap-2">
								<span>Disconnect {provider.name} from this assistant?</span>
								<button type="button" class="rounded-md px-2 py-1.5" on:click={() => (pendingDisconnect = '')}>Cancel</button>
								<button type="button" class="rounded-md px-2 py-1.5 text-red-700 dark:text-red-400" disabled={busy} on:click={() => disconnect(provider.id)}>Disconnect</button>
							</div>
						{:else}
							{#if provider.device}
								<button type="button" class="w-fit rounded-md border border-gray-200 px-3 py-1.5 dark:border-gray-700" disabled={busy}
									on:click={() => start(provider.id)}>{signInLabels[provider.id]}</button>
							{/if}
							<form class="flex flex-wrap items-end gap-2" on:submit|preventDefault={() => save(provider.id)}>
								<label class="flex min-w-0 flex-1 flex-col gap-1 text-xs">
									{provider.name} API key
									<input class="w-full rounded-md border border-gray-200 bg-transparent px-3 py-1.5 text-sm dark:border-gray-700"
										type="password" autocomplete="off" spellcheck={false} maxlength="4096" bind:value={key} />
								</label>
								<button type="submit" class="rounded-md bg-gray-900 px-3 py-1.5 text-white dark:bg-gray-100 dark:text-gray-900" disabled={busy || !key.trim()}>Save key</button>
							</form>
							{#if provider.status !== 'disconnected'}
								<button type="button" class="w-fit rounded-md text-red-700 dark:text-red-400" disabled={busy} on:click={() => (pendingDisconnect = provider.id)}>Disconnect</button>
							{/if}
						{/if}
					</div>
				{/if}
			</div>
		{/each}
	</div>
</section>
