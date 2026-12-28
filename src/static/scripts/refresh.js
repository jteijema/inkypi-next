// The panel runs independently of the page. Only the initiating view needs
// to follow the job; leaving the page doesn't cancel the hardware operation.
async function waitForRefresh(response) {
    const accepted = await response.json();
    if (!response.ok) throw new Error(accepted.error || accepted.message);
    if (response.status !== 202) return accepted;

    while (true) {
        await new Promise(resolve => setTimeout(resolve, 2000));
        const status = await fetch(accepted.status_url, {cache: 'no-store'});
        const result = await status.json();
        if (!status.ok) throw new Error(result.error);
        if (result.status === 'complete') return {success: true, message: 'Refresh complete.'};
        if (result.status !== 'running') {
            throw new Error('Refresh failed. Check the device log in Settings.');
        }
    }
}
