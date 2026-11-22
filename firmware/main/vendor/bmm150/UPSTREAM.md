Bosch Sensortec BMM150 SensorAPI

Source: https://github.com/boschsensortec/BMM150_SensorAPI

Commit: 0dce0617873cda1f6d51f6b7b961fdc2641e0c7c

Headers and BSD-3-Clause license retained unchanged. Local C patch: bmm150_get_regs and bmm150_set_regs propagate failed transport callbacks as BMM150_E_COM_FAIL. Upstream at the pinned commit silently returned success; tests/bmm150_transport.c reproduces the defect and verifies that a failed read cannot overwrite the previous magnetic sample. Factory trim compensation is not enclosure hard/soft-iron calibration.
